from dataclasses import replace
from types import SimpleNamespace
import pytest


@pytest.mark.parametrize('relay',['UR_A','R_LOAD'])
def test_chroma_trim_and_scan_wrap_measurement_with_relay(relay):
    from tests.test_standard_trim_contribution import _trim_spec,_schedule,CHROMA_TARGET
    from program_gen.standard_trim.function_blocks import render_standard_trim
    from tests.test_chroma_mldps_trim import _spec
    from program_gen.core.measurement_resource import MeasurementResource
    spec=replace(_spec(resource=MeasurementResource.PPMU),relay=relay)
    for f in render_standard_trim(spec,CHROMA_TARGET,_schedule(spec)):
        text=f.content.decode()
        on=f'SET_CBIT({relay}, ON, 2mS);';off=f'SET_CBIT({relay}, OFF, 2mS);'
        assert text.count(on)==text.count(off)==1
        assert text.index('RELAY_ON(VREF,PPMU_PDCL')<text.index(on)<text.index('JUDGE_PAT(enter_fbist_mode')
        assert text.index('JUDGE_PAT(exit_fbist_mode')<text.index(off)<text.index('POWER_OFF();')


def test_verify_relay_is_before_ppmu_connect_and_cleans_up_before_power_off():
    from program_gen.standard_verify_assembly import _render_body
    from program_gen.core.verify_modules import JudgeMeasurementKind
    from program_gen.core.measurement_resource import MeasurementResource
    m=SimpleNamespace(resource=MeasurementResource.PPMU,kind=JudgeMeasurementKind.VOLTAGE,pin='TP',requires_zero_reset=False)
    p=SimpleNamespace(steps=[SimpleNamespace(module='JUDGE',module_plan=SimpleNamespace(measurement=m))],test_number=1,initial_power_profile='VCC_TYP',relay='UR_A')
    text=_render_body('F',p,[],'chroma',None)
    assert text.index('POWER_ON(')<text.index('SET_CBIT(UR_A, ON, 2mS);')<text.index('RELAY_ON(TP,')
    assert text.index('RELAY_OFF(TP,')<text.index('SET_CBIT(UR_A, OFF, 2mS);')<text.index('POWER_OFF();')


def test_relay_must_be_declared_as_relay_not_io():
    from program_gen.core.user_relay import require_declared_relay
    f=SimpleNamespace(relay_pins=[SimpleNamespace(name='UR_A')],kp_channel=None)
    require_declared_relay('UR_A',f)
    require_declared_relay('/',f)
    with pytest.raises(ValueError,match='UNDECLARED'):require_declared_relay('PA0',f)
    with pytest.raises(ValueError):require_declared_relay('UR_A);BAD(',f)


def test_pin_dec_relay_reverse_keeps_shared_channels_and_site_count():
    from gui.roundtrip_relays import relay_channels
    assert relay_channels('PIN_LIST(CP_4S){R_LOAD = 0:0:1:1 = = UR;}','R_LOAD',4)==('0','0','1','1')
    with pytest.raises(ValueError):relay_channels('R_LOAD = 0:1 = 1 = IO;','R_LOAD',2)
    with pytest.raises(ValueError):relay_channels('R_LOAD = 0:1 = = UR;','R_LOAD',4)


def test_relay_definition_really_roundtrips_through_pin_dec_sheet():
    from io import BytesIO
    import openpyxl
    import pandas as pd
    from gui.workbook_editor import WorkbookEditor
    from gui.roundtrip_relays import plan_relay_pin_rows
    from program_gen.platform_program.facts import _compile_pin_bindings
    w=openpyxl.Workbook();s=w.active;s.title='PIN DEC'
    s.append(['CP NO','Pad No.:','X [um]','Y [um]','Trace','Con','E/C(Pad Name)','Site'])
    for i in range(1,5):s.append(['CP2',1,1,1,10+i,None,'PA0',i])
    b=BytesIO();w.save(b);e=WorkbookEditor(b.getvalue(),'pins.xlsx')
    q=plan_relay_pin_rows(e,'CP2','R_LOAD','R_LOAD=0:0:1:1==UR;',4)
    raw=e.apply(e.sha256,q['changes'],append_rows=q['appendRows'])
    result=WorkbookEditor(raw,'pins.xlsx');info=result.by_name['PIN DEC']
    frame=pd.DataFrame([[c['value'] for c in row] for row in info['rows'][1:]],columns=[c['label'] for c in info['columns']])
    pins=_compile_pin_bindings('chroma',frame,'PF0',4)
    relay=next(p for p in pins if p.name=='R_LOAD')
    assert relay.kind=='relay' and relay.channels==('0','0','1','1')
    assert plan_relay_pin_rows(result,'CP2','R_LOAD','R_LOAD=0:0:1:1==UR;',4)['changes']==[]
    with pytest.raises(ValueError,match='冲突'):plan_relay_pin_rows(result,'CP2','R_LOAD','R_LOAD=1:1:2:2==UR;',4)
