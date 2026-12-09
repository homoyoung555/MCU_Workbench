from io import BytesIO
import openpyxl
import pytest


def test_optional_columns_preserve_existing_parts_and_reject_unknown_schema():
    from gui.roundtrip_schema import add_columns
    from gui.workbook_editor import WorkbookEditor
    from zipfile import ZipFile
    w=openpyxl.Workbook();w.active.title='FLOW';w.active.append(['CP NO','item']);w.active.append(['CP2','Any_Test'])
    b=BytesIO();w.save(b);raw=b.getvalue()
    new=add_columns(raw,[{'sheet':'FLOW','label':'cases'}])
    e=WorkbookEditor(new,'a.xlsx')
    assert e.by_name['FLOW']['columns'][-1]['label']=='cases'
    assert e.by_name['FLOW']['maxCol']==3
    with ZipFile(BytesIO(raw)) as a,ZipFile(BytesIO(new)) as c:
        assert all(a.read(n)==c.read(n) for n in a.namelist() if n!='xl/worksheets/sheet1.xml')
    with pytest.raises(ValueError):add_columns(raw,[{'sheet':'FLOW','label':'madeup'}])


def test_cases_are_recovered_from_pin_modes_not_pattern_names():
    from gui.roundtrip_excel_completion import vih_cases
    text='F(){POWER_ON(VCC_TYP);JUDGE_PAT(init,__init);'
    for odd,even,p in [('F0','F0','foo'),('F1','F1','bar')]:
        text+=f'PIN_MODE(VILVIH_ODD,{odd},EDGE,MASK,IO_ON,OFF);PIN_MODE(VILVIH_EVEN,{even},EDGE,MASK,IO_ON,OFF);JUDGE_PAT({p},__{p});'
    text+='PIN_MODE(VILVIH_ODD,NRZ,EDGE,ENABLE,IO_NRZ,OFF);PIN_MODE(VILVIH_EVEN,NRZ,EDGE,ENABLE,IO_NRZ,OFF);POWER_OFF();}'
    assert vih_cases(text)['cases']==['LL','HH']
    assert vih_cases(text)['patterns']==['init','foo','bar']
    assert vih_cases(text.replace('JUDGE_PAT(bar,__bar);','if(flag){JUDGE_PAT(bar,__bar);}')) is None


def test_download_session_is_exact_and_does_not_swallow_debug_code():
    from gui.roundtrip_excel_completion import download_session, sessions
    source='F(){POWER_ON(VCC_MAX);TEST_NUM++;TEST_NO(TEST_NUM);DATALOG_MSG="foo";JUDGE_PAT(foo,__foo);POWER_OFF();POWER_ON(VCC_TYP);DEBUG_BREAK();POWER_OFF();}'
    parts=sessions(source)
    assert len(parts)==2
    assert download_session(parts[0][2])=={'power':'VCC_MAX','pattern':'foo'}
    assert download_session(parts[1][2]) is None
    assert sessions(source.replace('POWER_ON(VCC_MAX);','if(flag){POWER_ON(VCC_MAX);').replace('POWER_OFF();POWER_ON','POWER_OFF();}POWER_ON'))==[]


def test_dc_settling_wait_is_after_force_and_before_measurement():
    from flow_recipe import parse_recipe
    from types import SimpleNamespace
    from program_gen.core.dc_parametric import RpdRpuPlan,DcPhase,DcForce,DcMeasurement
    from program_gen.platforms.chroma.dc_parametric_renderer import render_dc_parametric
    wait=parse_recipe('DC_TEST(SWAIT=50uS)')[0].time_parameter('SWAIT')
    phases=tuple(DcPhase(i,str(i),DcForce('VOLTAGE','0V'),DcMeasurement(-1,1,'uA'),'p'+str(i),wait) for i in range(2))
    plan=RpdRpuPlan(0,'CP2','Any_Test',None,'VCC_TYP',phases)
    facts=SimpleNamespace(platform='chroma',cp='CP2',pin_groups=SimpleNamespace(dc_groups=('A',),leakage_odd=('A',),leakage_even=('B',)))
    text=render_dc_parametric(plan,'Any_Test',1,facts).content
    assert text.count('WAIT(50uS);')==2
    assert 'FORCE_V_PPMU(MT_GROUP_PINS,0V,,@200uA,,2mS);\n    WAIT(50uS);\n    JUDGE_I_PPMU' in text


def test_linear_prefix_preserves_trailing_debug_compare_and_rejects_hidden_logic():
    from gui.roundtrip_partial_sequence import prefix
    files={'pat/C.pat':b'HEADER\nPA1;\nSPM_PATTERN(C){HL_ST:\n*H*TS1;\n*H*;\nHL_SP:\n*X*STOP;\n}'}
    s='POWER_ON(VCC_TYP);WAIT(20mS);JUDGE_PAT(C:HL_ST,C:HL_SP);DEBUG_BREAK();JUDGE_PAT(C:HL_ST,C:HL_SP);POWER_OFF();'
    p=prefix(s,files)
    assert p['facts']['step']=='W20'
    assert s[p['end']:].startswith('DEBUG_BREAK();')
    with pytest.raises(ValueError):prefix(s.replace('WAIT(20mS);','x=3;WAIT(20mS);'),files)


def test_dc_wait_is_accepted_by_upper_compiler_without_enabling_other_verify_waits():
    from tests.test_trim_recipe import _flow_frame,_pattern_frame
    from program_gen.core.recipe_trim import compile_trim_recipe_plans,TrimRecipeError
    f=_flow_frame().iloc[:1].copy()
    f.loc[0,['item','type','mode','Recipe']]=['Any_DC','verify','swd','DC_TEST(SWAIT=2MS)']
    assert compile_trim_recipe_plans(f,_pattern_frame())=={}
    f.loc[0,['item','mode','Recipe']]=['Mr_VDDD_DC','fbist','ENTER-JUDGE(SWAIT=2MS)']
    with pytest.raises(TrimRecipeError):compile_trim_recipe_plans(f,_pattern_frame())


def test_dc_wait_projection_keeps_extra_pre_force_in_residual():
    from types import SimpleNamespace
    from gui.roundtrip_dc_waits import extend_dc_waits
    labels=['CP NO','item','mode','type','meas pin','sub','Recipe']
    values=[['CP2','Any_DC','swd','verify','DC',sub,None] for sub in ('VOL_Test','VOH_Test')]
    e=SimpleNamespace(by_name={'FLOW':{'columns':[{'label':n} for n in labels],'rows':[[]]+[[{'value':v} for v in row] for row in values]}})
    before='F(){'+''.join(f'FORCE_I_PPMU(G,{i}mA,@32mA,,6V,-2V,3mS);JUDGE_V_PPMU(G,0V,1V,2mS);' for i in [4,-4])+'}'
    after=before.replace('JUDGE_V_PPMU','WAIT(2mS);JUDGE_V_PPMU').replace('FORCE_I_PPMU(G,4mA','FORCE_I_PPMU(G,0mA,@2mA,,6V,-2V,3mS);FORCE_I_PPMU(G,4mA')
    c={'id':'x','name':'Any_DC','kind':'function','before':before,'after':after}
    q=extend_dc_waits(e,{'target':{'cp':'CP2'},'changes':[c]},{'changes':[],'projections':[],'consumed':[]})
    assert len(q['changes'])==2 and all(v['value']=='DC_TEST(SWAIT=2MS)' for v in q['changes'])
    assert q['consumed']==[] and '@2mA' not in q['projections'][0]['expected']
