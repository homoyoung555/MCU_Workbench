"""Compiler-owned finite current cases. No workbook reads or platform rendering."""
from dataclasses import dataclass
from decimal import Decimal
import math
import re
from program_gen.core.run_sequence import LevelSequenceAction

CASE_COLUMNS=('I range','I clamp','V range','meas count','meas interval','meas settle','trigger PAT','send PAT','send label')
CURRENT_RANGES=('5uA','25uA','250uA','2.5mA','25mA','500mA','1A')


def text(value):
    return '' if value is None or str(value).strip().lower() in ('nan','none','/') else str(value).strip()


def amps(value):
    m=re.fullmatch(r'([+-]?\d+(?:\.\d+)?)(nA|uA|mA|A)',text(value))
    if not m:raise ValueError('FW.CASE.CURRENT: '+str(value))
    return float(Decimal(m[1])*{'A':Decimal('1'),'mA':Decimal('.001'),'uA':Decimal('.000001'),'nA':Decimal('.000000001')}[m[2]])


def duration(value, default):
    v=text(value) or default
    m=re.fullmatch(r'(\d+)(ms|us)',v,re.I)
    if not m or int(m[1])<1:raise ValueError('FW.CASE.TIME: '+v)
    return str(int(m[1]))+('mS' if m[2].lower()=='ms' else 'uS')


@dataclass(frozen=True)
class CaseSettings:
    current_range: str
    current_clamp: str
    voltage_range: str
    samples: int
    interval: str
    settle: str
    range_source: str
    warnings: tuple[str,...]


def compile_case_settings(record, *, low, high, unit):
    wanted=max(abs(amps(str(float(low))+unit)),abs(amps(str(float(high))+unit)))
    explicit=text(record.get('I range')).lstrip('@')
    clamp=text(record.get('I clamp'))
    required=max(wanted,abs(amps(clamp)) if clamp else 0)
    selected=explicit or next((r for r in CURRENT_RANGES if amps(r)>=required),None)
    if selected not in CURRENT_RANGES:raise ValueError('FW.CASE.RANGE_UNSUPPORTED: '+str(selected))
    clamp=clamp or selected
    if not 0<amps(clamp)<=amps(selected):raise ValueError('FW.CASE.CLAMP_OUT_OF_RANGE')
    voltage=text(record.get('V range')).lstrip('@') or '6V'
    # Only the existing 6V MLDPS contract is supported in this slice.
    if voltage!='6V':raise ValueError('FW.CASE.VOLTAGE_RANGE_UNSUPPORTED: '+voltage)
    count=float(text(record.get('meas count')) or '32')
    if not math.isfinite(count) or count!=int(count) or not 1<=count<=65535:raise ValueError('FW.CASE.SAMPLE_COUNT')
    warnings=('判限超出所选电流量程，已保留显式配置值，请核对',) if wanted>amps(selected) else ()
    return CaseSettings(selected,clamp,voltage,int(count),duration(record.get('meas interval'),'50uS'),duration(record.get('meas settle'),'2mS'),'explicit' if explicit else 'auto',warnings)


@dataclass(frozen=True)
class CurrentCase:
    sub: str
    codes: tuple[int,...]
    low: float
    high: float
    unit: str
    wait_ms: int
    settings: CaseSettings


@dataclass(frozen=True)
class CurrentCaseLoop:
    rail: str
    power_profile: str
    trigger: LevelSequenceAction
    send_pin: str
    legacy_tail: bool
    cases: tuple[CurrentCase,...]
    trigger_name: str | None = None
    send_name: str | None = None
    label_prefix: str = 'S'


def compile_current_case_loop(plan, flow):
    from program_gen.core.firmware_test import KeilPhase
    from program_gen.core.run_sequence import LevelSequenceAction,SendCodeAction,WaitAction
    from program_gen.core.firmware_force import SupplyForceAction
    from program_gen.core.firmware_judge import ScalarMeasurementJudgePlan
    flags=[isinstance(p,KeilPhase) and any(op.name=='RUN_SEQUENCE' and op.named_parameter('CASES')=='LOOP' for op in p.operations) for p in plan.phases]
    if not any(flags):return None
    if not all(flags):raise ValueError('FW.CASE.MIXED: CASES=LOOP must cover every row of the item')
    cases=[];contract=None
    for p in plan.phases:
        a=p.actions;j=p.judge
        if not p.new_power_session or p.cleanup_actions:raise ValueError('FW.CASE.SESSION: each case requires SESSION=NEW without custom cleanup')
        if not isinstance(j,ScalarMeasurementJudgePlan) or j.kind.value!='CURRENT':raise ValueError('FW.CASE.JUDGE: only current cases supported')
        if len(a)<4 or not isinstance(a[0],LevelSequenceAction) or not isinstance(a[-2],SupplyForceAction) or not isinstance(a[-1],WaitAction) or not all(isinstance(x,SendCodeAction) for x in a[1:-2]):
            raise ValueError('FW.CASE.SHAPE: require trigger, byte commands, F, wait')
        sends=a[1:-2];force=a[-2]
        if force.rail!=j.pin or force.voltage!=p.power_profile or any(x.pin!=sends[0].pin or x.legacy_tail!=sends[0].legacy_tail for x in sends):raise ValueError('FW.CASE.CONTRACT')
        current=(j.pin,p.power_profile,a[0],sends[0].pin,sends[0].legacy_tail,len(sends))
        if contract is not None and contract!=current:raise ValueError('FW.CASE.INCOMPATIBLE_ROWS: trigger, pins, power and command width must agree')
        contract=current
        if not re.fullmatch(r'[A-Za-z_]\w*',p.sub,re.ASCII):raise ValueError('FW.CASE.SUB_NAME')
        cases.append(CurrentCase(p.sub,tuple(x.value for x in sends),j.low_limit,j.high_limit,j.unit,a[-1].duration_ms,compile_case_settings(flow.iloc[p.row],low=j.low_limit,high=j.high_limit,unit=j.unit)))
    if len({c.sub for c in cases})!=len(cases):raise ValueError('FW.CASE.SUB_DUPLICATE')
    if len({(c.settings.samples,c.settings.interval,c.settings.settle) for c in cases})!=1:raise ValueError('FW.CASE.MEASUREMENT_CONTRACT: sample settings must match within loop')
    names=[]
    for p in plan.phases:
        r=flow.iloc[p.row];entry=(text(r.get('trigger PAT')) or None,text(r.get('send PAT')) or None,text(r.get('send label')) or 'S')
        if any(v and (len(v)>32 or not re.fullmatch(r'[A-Za-z_]\w*',v,re.ASCII)) for v in entry[:2]) or entry[2] not in ('S','s'):raise ValueError('FW.CASE.PATTERN_NAME')
        names.append(entry)
    if len(set(names))!=1:raise ValueError('FW.CASE.PATTERN_CONFLICT')
    return CurrentCaseLoop(*contract[:5],tuple(cases),*names[0])
