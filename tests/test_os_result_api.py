from types import SimpleNamespace
import pytest
from program_gen.os_assembly import OsRenderContext
from program_gen.platforms.chroma.os_renderer import render_os_body


@pytest.mark.parametrize('cp',['CP1','CP2'])
@pytest.mark.parametrize('kp',[False,True])
@pytest.mark.parametrize('sites',[(0,),(0,1,2,3)])
def test_os_uses_ex_for_every_power_rail_and_site_group(cp,kp,sites):
    groups=((tuple(s for s in sites if s%2==0),'EVEN'),(tuple(s for s in sites if s%2),'ODD'))
    context=OsRenderContext(kp,('SUPPLY_A','SUPPLY_B'),'SUPPLY_A+SUPPLY_B',groups)
    body=render_os_body(SimpleNamespace(item='OS_TEST',cp=cp,relay=None),context=context,test_number=200)
    count=sum(bool(s) for s,_ in groups)
    for rail in context.power_pins:
        assert body.count(f'RESULT_MLDPS_EX(SOCKET,{rail})')==count
    assert 'RESULT_MLDPS(' not in body
    assert body.count('WAIT(10mS)')==count*2
    assert 'JUDGE_V_PPMU(IO_ALLPINS-TP' in body


def test_cp3_direct_judge_is_unchanged_and_computed_results_keep_numeric_api():
    from program_gen.platforms.chroma.measurement import mldps_result
    body=render_os_body(SimpleNamespace(item='OS_TEST',cp='CP3',relay=None),context=OsRenderContext(False,('SUPPLY_A',),'SUPPLY_A',()),test_number=200)
    assert 'JUDGE_V_MLDPS(SUPPLY_A,-1.2V,-0.09V,2mS)' in body
    assert 'RESULT_MLDPS' not in body
    assert mldps_result('VREFP')=='RESULT_MLDPS(SOCKET, VREFP)'
