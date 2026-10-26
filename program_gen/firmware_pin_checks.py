"""Read-only, target-specific checks on typed firmware pin references."""
from program_gen.core.firmware_test import KeilPhase
from program_gen.core.run_sequence import LevelSequenceAction, SendCodeAction
from program_gen.core.firmware_force import SupplyForceAction, ForceVoltageAction, ClockForceAction, ClockStopAction
from program_gen.core.firmware_judge import DigitalCompareJudgePlan, ScalarMeasurementJudgePlan, SramValueJudgePlan
from program_gen.core.verify_modules import JudgeMeasurementKind
from program_gen.diagnostics import Diagnostic, WorkbookProvenance
from program_gen.platform_program.facts import compile_pin_map_facts
from program_gen.render_plan import TargetKey


def phase_pin_references(phase):
    """Yield field, pin, expected electrical kind from already parsed plans."""
    for action in phase.actions:
        if isinstance(action, (LevelSequenceAction, SendCodeAction)):
            yield 'L', 'step', action.pin, 'io'
        elif isinstance(action, SupplyForceAction):
            yield 'Q', 'meas pin / F', action.rail, 'pwr'
        elif isinstance(action, ForceVoltageAction):
            for point in action.points:
                yield 'Q', 'meas pin / F', point.pin, 'io'
        elif isinstance(action, (ClockForceAction, ClockStopAction)):
            for signal in action.signals:
                yield 'P', 'FV/FI / F', signal.pin, 'io'
    judge = phase.judge
    if isinstance(judge, DigitalCompareJudgePlan):
        for pin in judge.pins:
            yield 'Q', 'meas pin / JUDGE', pin, 'io'
    elif isinstance(judge, ScalarMeasurementJudgePlan):
        kind = 'pwr' if judge.kind is JudgeMeasurementKind.CURRENT else 'io'
        yield 'Q', 'meas pin / JUDGE', judge.pin, kind
    elif isinstance(judge, SramValueJudgePlan):
        yield 'F', 'SRAM_CAPTURE / VERSION SWD PIN', judge.capture.capture_pin, 'io'


def check_firmware_target_pins(workbook, plans):
    """Warn for each unavailable Chroma target without disabling valid targets."""
    diagnostics = []
    seen = set()
    version = workbook.dataframe('VERSION')
    for _, record in version.iterrows():
        cp = str(record.get('CP num', '')).strip().upper()
        variants = ('lab', 'production') if str(record.get('tester', '')).strip().casefold() == 'chroma' else ('lab',)
        relevant = [plan for plan in plans.values() if plan.cp.upper() == cp]
        if not relevant:
            continue
        for variant in variants:
            target = TargetKey('chroma', cp, variant, 'PIN_REFERENCE_CHECK')
            try:
                facts = compile_pin_map_facts(workbook, target)
            except ValueError as exc:
                diagnostics.append(Diagnostic(
                    'PF.TARGET.PIN_MAP_INVALID', 'WARN',
                    f'Chroma / {cp} / {variant}: 管脚定义无法解析：{exc}',
                    WorkbookProvenance('PIN DEC', '', workbook.identity, workbook.source_sha256),
                    '修正该目标的 PIN DEC 定义后再生成；其他目标单独检查。',
                    category='目标管脚'))
                continue
            pins = {pin.name.casefold(): pin.kind for pin in facts.pins}
            label = '量产' if variant == 'production' else 'LAB'
            for plan in relevant:
                for phase in plan.phases:
                    if not isinstance(phase, KeilPhase):
                        continue
                    for column, field, pin, expected in phase_pin_references(phase):
                        actual = pins.get(pin.casefold())
                        if actual == expected:
                            continue
                        key = (cp, variant, phase.row, column, pin.casefold(), expected)
                        if key in seen:
                            continue
                        seen.add(key)
                        reason = '未声明' if actual is None else f'类型为 {actual}，需要 {expected}'
                        diagnostics.append(Diagnostic(
                            'PF.TARGET.PIN_UNDECLARED' if actual is None else 'PF.TARGET.PIN_KIND_INVALID',
                            'WARN', f'Chroma / {cp} / {label}：FLOW 第 {phase.row + 2} 行 '
                            f'{plan.item} 的 {field} 引用管脚 {pin}，该目标管脚{reason}，此目标无法生成。',
                            WorkbookProvenance('FLOW', f'{column}{phase.row + 2}', workbook.identity, workbook.source_sha256),
                            '核对该行 step、meas pin 与对应版本 PIN DEC；不要自动换脚或删除测试。其他目标不受此提醒影响。',
                            category='目标管脚'))
    return diagnostics
