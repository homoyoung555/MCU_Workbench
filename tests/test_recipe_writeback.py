from types import SimpleNamespace
import pytest
from flow_recipe import parse_recipe


def test_recipe_preparation_and_wait_are_typed():
    from program_gen.core.recipe_preparation import compile_preparation,chroma_preparation
    call=parse_recipe('ENTER(PRE_V=0V,PRE_RANGE=32MA,PRE_WAIT=2MS,WAIT=30MS)')[0]
    p=compile_preparation(call,'VREFP')
    assert chroma_preparation(p)==('  FORCE_V_PPMU(VREFP, 0.0V, ,@32mA, , 2mS);',)
    assert call.time_parameter('WAIT').canonical=='30MS'


def test_recipe_preparation_requires_complete_settings():
    from program_gen.core.recipe_preparation import compile_preparation
    with pytest.raises(ValueError):compile_preparation(parse_recipe('ENTER(PRE_V=0V)')[0],'VREFP')


def test_native_enter_wait_is_emitted():
    from program_gen.core.verify_modules import EnterPlan
    from program_gen.core.run_pattern import PatternResourceRef
    from program_gen.platforms.chroma.verify_module_adapter import adapt_enter
    p=EnterPlan(PatternResourceRef('enter_a','pattern:enter_a',('START','END')),wait=parse_recipe('ENTER(WAIT=30MS)')[0].time_parameter('WAIT'))
    lines=adapt_enter(p).statements
    assert lines.index('  WAIT(30mS);')>lines.index('  JUDGE_PAT(enter_a,__enter_a);')


@pytest.mark.parametrize('cp,item',[('CP1','Vrefbuf1P024'),('CP2','SenseAlpha'),('CP3','RailBeta')])
def test_scalar_projection_uses_schema_ownership_not_item_name(cp,item):
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)']
    values=[cp,item,'verify','ENTER-JUDGE-EXPORT','TP','V','1.019','1.029']
    editor=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns],[{'value':v} for v in values]]}})
    before=f'{item}_Verify(){{JUDGE_V_PPMU(TP,1.019V,1.029V,2mS,8,AVE,50uS,,);}}'
    change={'id':'x','kind':'function','mode':'parameter','name':item+'_Verify','before':before,'after':before.replace('1.019V','1.015V'),'parameterCandidates':[]}
    result=prepare_writeback(editor,{'scope':'incremental','target':{'cp':cp},'changes':[change]})
    assert result['changes']==[{'sheet':'FLOW','cell':'G2','old':'1.019','value':'1.015'}]
    assert result['consumed']==['x']


@pytest.mark.parametrize('item',['Vrefbuf1P024','SenseAlpha'])
def test_candidate_hints_without_source_proof_are_never_written(item):
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)']
    values=['CP2',item,'verify','ENTER-JUDGE-EXPORT','TP','V','1.019','1.029']
    editor=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns],[{'value':v} for v in values]]}})
    change={'id':'x','kind':'function','mode':'parameter','name':item+'_Verify','after':item+'_Verify(){}','parameterCandidates':[{'call':'JUDGE_V_PPMU','index':0,'argument':1,'before':'1.019V','after':'1.015V'}]}
    result=prepare_writeback(editor,{'scope':'incremental','target':{'cp':'CP2'},'changes':[change]})
    assert not result['changes'] and not result['consumed']


def test_residual_guards_reject_old_copy_but_allow_unrelated_cells():
    from gui.roundtrip_writeback import validate_writeback_guards
    editor=SimpleNamespace(by_name={'FLOW':{'rows':[[{'value':1.015},{'value':'unrelated new value'}]]}})
    profile={'writebackGuards':[{'sheet':'FLOW','cell':'A1','value':'1.015'}]}
    validate_writeback_guards(editor,profile)
    editor.by_name['FLOW']['rows'][0][0]['value']=1.019
    with pytest.raises(ValueError,match='回写后的母本'):validate_writeback_guards(editor,profile)


def test_guard_information_survives_profile_export_import():
    import json
    from tests.test_debug_incremental import profile as make_profile
    from tests.test_debug_roundtrip import BASE
    from program_gen.core.debug_roundtrip import profile_from_json
    p=make_profile(BASE.replace('16,AVE','8,AVE'))
    p['writebackGuards']=[{'sheet':'FLOW','cell':'R49','value':'1.015'}]
    assert profile_from_json(json.dumps(p).encode())['writebackGuards']==p['writebackGuards']


def test_other_verify_limit_is_written_back():
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)','Vcc']
    values=['CP1','Vddk','verify','ENTER\nJUDGE\nEXPORT','TP','V','0.8','1','VCC_TYP']
    e=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns],[{'value':v} for v in values]]}})
    c={'id':'x','kind':'function','mode':'parameter','name':'Vddk_Verify','before':'Vddk_Verify(){POWER_ON(VCC_TYP);JUDGE_V_PPMU(TP,0.8V,1V,2mS,8,AVE,50uS,,);}', 'after':'Vddk_Verify(){POWER_ON(VCC_TYP);JUDGE_V_PPMU(TP,0.75V,1V,2mS,8,AVE,50uS,,);}', 'parameterCandidates':[]}
    p={'scope':'incremental','target':{'cp':'CP1'},'changes':[c]}
    result=prepare_writeback(e,p)
    assert result['changes']==[{'sheet':'FLOW','cell':'G2','old':'0.8','value':'0.75'}]
    assert result['consumed']==['x']


def test_partial_snapshot_keeps_custom_code_and_projects_limit():
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)','Vcc']
    values=['CP1','Ldo33','verify','ENTER\nJUDGE\nEXPORT','TP','V','3.2','3.4','VCC_TYP']
    e=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns],[{'value':v} for v in values]]}})
    before='Ldo33_Verify(){POWER_ON(VCC_TYP);JUDGE_V_PPMU(TP,3.2V,3.4V,2mS,8,AVE,50uS,,);}'
    after=before.replace('VCC_TYP','VCC_MAX').replace('3.2V','3.0V').replace('POWER_ON','SET_CBIT(UR_LDO,ON,2mS);POWER_ON')
    c={'id':'x','kind':'function','mode':'item-snapshot','name':'Ldo33_Verify','before':before,'after':after,'parameterCandidates':[]}
    result=prepare_writeback(e,{'scope':'incremental','target':{'cp':'CP1'},'changes':[c]})
    assert {v['cell'] for v in result['changes']}=={'G2','I2'}
    assert not result['consumed']
    assert result['projections'][0]['expected']==before.replace('VCC_TYP','VCC_MAX').replace('3.2V','3.0V')


def test_version_guards_survive_import():
    import json
    from tests.test_debug_incremental import profile as make_profile
    from tests.test_debug_roundtrip import BASE
    from program_gen.core.debug_roundtrip import profile_from_json
    p=make_profile(BASE.replace('16,AVE','8,AVE'))
    p['writebackGuards']=[{'sheet':'VERSION','cell':'R2','value':'5.7'}]
    assert profile_from_json(json.dumps(p).encode())['writebackGuards']==p['writebackGuards']


def test_projection_proof_only_normalizes_numeric_spelling():
    from gui.roundtrip_writeback import _same_source
    assert _same_source('f(){X(3.0V,8);}', 'f(){X(3V,8);}')
    assert not _same_source('f(){X(3V,8);}', 'f(){X(3V,16);}')
    assert not _same_source('f(){X("3.0");}', 'f(){X("3");}')


def test_vposp_declaration_does_not_change_derived_verify_limits():
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)']
    e=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns]]}})
    p={'scope':'incremental','target':{'cp':'CP1'},'changes':[{'id':'x','kind':'global','mode':'custom','name':'VPOSP_TAR','before':'double VPOSP_TAR = 1.4;','after':'double VPOSP_TAR = 1.41;'}]}
    q=prepare_writeback(e,p)
    assert not q['changes'] and not q['consumed']
    assert '全局' in q['unresolved'][0]['reason']


@pytest.mark.parametrize('suffix',['Trim','Dac_Loop'])
def test_trim_and_scan_project_shared_row_fields_without_consuming_relay_logic(suffix):
    from gui.roundtrip_writeback import prepare_writeback
    columns=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)','Vcc']
    values=['CP2','Ldo33','trim','ENTER-TRIM','TP','V','3.2','3.4','VCC_TYP']
    e=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in columns],'rows':[[{'value':v} for v in columns],[{'value':v} for v in values]]}})
    before=f'Ldo33_{suffix}(){{POWER_ON(VCC_TYP);JUDGE_V_PPMU(TP,3.2V,3.4V,2mS);}}'
    after=before.replace('VCC_TYP','VCC_MAX').replace('3.2V','3V').replace('POWER_ON','SET_CBIT(UR_LDO,ON,2mS);POWER_ON')
    p={'scope':'incremental','target':{'cp':'CP2'},'changes':[{'id':'x','kind':'function','name':'Ldo33_'+suffix,'mode':'item-snapshot','before':before,'after':after}]}
    other='Trim' if suffix=='Dac_Loop' else 'Dac_Loop'
    p['changes'].append({'id':'y','kind':'function','name':'Ldo33_'+other,'mode':'item-snapshot','before':before.replace(suffix,other),'after':after.replace(suffix,other)})
    q=prepare_writeback(e,p)
    assert {(c['cell'],c['value']) for c in q['changes']}=={('G2','3'),('I2','VCC_MAX')}
    assert not q['consumed']


def test_single_scan_edit_does_not_change_the_unchanged_trim_via_shared_cell():
    from gui.roundtrip_writeback import prepare_writeback
    cols=['CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)','Vcc']
    vals=['CP1','Ldo33','trim','ENTER-TRIM','TP','V','3.2','3.4','VCC_TYP']
    e=SimpleNamespace(sha256='ABC',by_name={'FLOW':{'columns':[{'label':v} for v in cols],'rows':[[{'value':v} for v in cols],[{'value':v} for v in vals]]}})
    before='Ldo33_Dac_Loop(){POWER_ON(VCC_TYP);JUDGE_V_PPMU(TP,3.2V,3.4V,2mS);}'
    p={'scope':'incremental','target':{'cp':'CP1'},'changes':[{'id':'x','kind':'function','name':'Ldo33_Dac_Loop','before':before,'after':before.replace('3.2V','3V')}]}
    q=prepare_writeback(e,p)
    assert not q['changes'] and not q['consumed']
    assert any('共用母本字段' in v['reason'] for v in q['unresolved'])
