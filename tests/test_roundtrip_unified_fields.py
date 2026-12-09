from types import SimpleNamespace
import pytest

def test_time_declarations_are_owned_but_macros_are_not():
    from program_gen.core.chroma_source import declaration_ranges
    assert 'SLOW' in declaration_ranges('TIME SLOW = 20000nS;\nf(){}')
    assert not declaration_ranges('#define SLOW 20000nS\nf(){}')

@pytest.mark.parametrize('kind',['vol','rpu'])
def test_dc_reconnects_digital_path_before_each_configuration(kind):
    from program_gen.core.dc_parametric import VolVohPlan,RpdRpuPlan,DcPhase,DcForce,DcMeasurement
    from program_gen.platforms.chroma.dc_parametric_renderer import render_dc_parametric
    cls=VolVohPlan if kind=='vol' else RpdRpuPlan
    phases=tuple(DcPhase(i,'phase'+str(i),DcForce('CURRENT' if kind=='vol' else 'VOLTAGE','4mA' if kind=='vol' else '0V'),DcMeasurement(0,1,'V' if kind=='vol' else 'uA'),'pat'+str(i)) for i in range(2))
    plan=cls(0,'CP2','DC_Test',None,'VCC_TYP',phases)
    facts=SimpleNamespace(platform='chroma',cp='CP2',pin_groups=SimpleNamespace(dc_groups=('DC1',),leakage_odd=('A',),leakage_even=('B',)))
    text=render_dc_parametric(plan,'DC_Test',1,facts).content
    for i in range(1,2):
        at=text.index('JUDGE_PAT(pat'+str(i))
        assert text.rfind('RELAY_ON(IO_ALLPINS,PDCL,2mS);',0,at)>text.rfind('RELAY_OFF(IO_ALLPINS,PDCL,2mS);',0,at)

@pytest.mark.parametrize('cp',['CP1','CP2','CP3'])
def test_download_projection_is_cp_scoped_and_keeps_prelude(cp):
    from gui.roundtrip_fields import extend_fields
    labels=['CP NO','item','mode','step'];values=[cp,'Download_Code','hex','OLD']
    editor=SimpleNamespace(by_name={'FLOW':{'columns':[{'label':n} for n in labels],'rows':[[{'value':n} for n in labels],[{'value':v} for v in values]]}})
    before='Download_Code(){JUDGE_PAT(OLD,__OLD);}'
    after='Download_Code(){WAIT(2mS);JUDGE_PAT(NEW,__NEW);}'
    p={'target':{'cp':cp},'changes':[{'kind':'function','id':'x','name':'Download_Code','before':before,'after':after}]}
    r=extend_fields(editor,p,{'changes':[],'consumed':[],'projections':[]})
    assert r['changes']==[{'sheet':'FLOW','cell':'D2','old':'OLD','value':'NEW'}]
    assert r['consumed']==[]
    assert r['projections'][0]['expected']=='Download_Code(){JUDGE_PAT(NEW,__NEW);}'

def test_clock_projection_rejects_hidden_executable_statements():
    from program_gen.core.clock_sequence_reverse import model
    with pytest.raises(ValueError):model('F(){POWER_ON(VCC_TYP);x=42;POWER_OFF();}',{})

def test_literal_string_dynamic_patterns_are_checked_and_not_emitted():
    from program_gen.core.dynamic_pattern import expand_for_validation
    source='F(){char mode[2][4]={"A","B"};char st[20],sp[20];sprintf(st,"PAT_%s",mode[i]);sprintf(sp,"__PAT_%s",mode[i]);JUDGE_PAT(S:st,S:sp);}'
    files={f'{n}.pat':f'SPM_PATTERN({n}){{*0* STOP;}}'.encode() for n in ('PAT_A','PAT_B')}
    checked,proof=expand_for_validation(source,files)
    assert 'JUDGE_PAT(S:' not in checked and len(proof)==1
    assert 'JUDGE_PAT(S:' in source
    with pytest.raises(ValueError):expand_for_validation(source,{'PAT_A.pat':files['PAT_A.pat']})

def test_added_code_preserves_include_macro_and_global_declaration_order():
    from tests.test_debug_roundtrip import BASE,TARGET,package,plan,source
    from program_gen.core.debug_roundtrip import analyze_packages,compile_profile,apply_profile
    prefix='#define MAX_SITE 8\n'
    before=prefix+BASE
    after=prefix+'int EXTRA[MAX_SITE];\n'+BASE+'\nAdded_Test(){WAIT(1mS);}\n'
    p=compile_profile(analyze_packages(package(before),package(after),TARGET),[],{},'order',scope='incremental')
    generated=source(apply_profile(plan(before),p))
    assert generated.startswith(prefix)
    assert generated.index('int EXTRA[MAX_SITE]')<generated.index('Added_Test()')


def test_download_rename_does_not_rewrite_unrelated_strings_or_identifiers():
    from gui.roundtrip_fields import extend_fields
    labels=['CP NO','item','mode','step'];values=['CP2','Flash_Run','hex','OLD']
    editor=SimpleNamespace(by_name={'FLOW':{'columns':[{'label':n} for n in labels],'rows':[[],[{'value':v} for v in values]]}})
    before='Flash_Run(){PRINT("OLD");int OLD_COUNTER=1;JUDGE_PAT(OLD,__OLD);}'
    after=before.replace('JUDGE_PAT(OLD,__OLD)','JUDGE_PAT(NEW,__NEW)')
    c={'kind':'function','id':'x','name':'Flash_Run','before':before,'after':after}
    q=extend_fields(editor,{'target':{'cp':'CP2'},'changes':[c]},{'changes':[],'consumed':[],'projections':[]})
    assert q['projections'][0]['expected']==after
    assert q['consumed']==['x']
