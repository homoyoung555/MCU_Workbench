import pytest
from program_gen.core.local_source_edits import compile_edits,apply_edits

BASE='F(){POWER_ON(VCC_TYP);set_dac(code);JUDGE_V(TP,1V,2V);POWER_OFF();}'
EDIT=BASE.replace('set_dac(code);','set_dac(code);for(int i=0;i<3;i++){WAIT(2mS);}')

def test_loop_patch_preserves_new_limits_and_supply():
    edits=compile_edits(BASE,EDIT)
    assert edits and all('POWER_ON' not in e['replacement'] for e in edits)
    fresh=BASE.replace('1V,2V','0.9V,2.1V').replace('VCC_TYP','VCC_MAX')
    got=apply_edits(BASE,EDIT,fresh)
    assert 'for(int i=0;i<3;i++){WAIT(2mS);}' in got
    assert '0.9V,2.1V' in got and 'VCC_MAX' in got


def test_same_region_change_is_conflict():
    with pytest.raises(ValueError):apply_edits(BASE,EDIT,BASE.replace('set_dac(code);','set_dac(other);'))


def test_changed_control_scope_is_conflict():
    with pytest.raises(ValueError):apply_edits(BASE,EDIT,BASE.replace('set_dac(code);','if(flag){set_dac(code);}'))


def test_idempotent_and_comments():
    assert apply_edits(BASE,EDIT,EDIT)==EDIT
    got=apply_edits(BASE,EDIT,BASE.replace('set_dac(code);','set_dac(code); /* keep */'))
    assert '/* keep */' in got


def test_delete_and_replace_keep_other_generation_changes():
    changed=BASE.replace('set_dac(code);','').replace('POWER_OFF();','RESET();')
    got=apply_edits(BASE,changed,BASE.replace('1V,2V','3V,4V'))
    assert 'set_dac' not in got and 'RESET();' in got.replace(' ','') and '3V,4V' in got


def test_incremental_roundtrip_keeps_loop_and_new_excel_limit():
    import json
    from tests.test_debug_roundtrip import BASE as source_base,plan,source
    from tests.test_debug_incremental import profile
    from program_gen.core.debug_roundtrip import profile_from_json,apply_profile,RoundtripConflict
    edited=source_base.replace('POWER_ON(3.3V);','POWER_ON(3.3V);for(int k=0;k<3;k++){WAIT(2mS);}')
    p=profile_from_json(json.dumps(profile(edited)).encode())
    assert p['changes'][0]['mode']=='local-edits'
    generated=source(apply_profile(plan(source_base.replace('0.9V','0.8V')),p))
    assert '0.8V' in generated and 'for(int k=0;k<3;k++){WAIT(2mS);}' in generated
    p['changes'][0]['localEdits'][0]['replacement']='BAD();'
    with pytest.raises(ValueError):profile_from_json(json.dumps(p).encode())


def test_native_unit_suffix_is_not_separated_from_numeric_edit():
    before='F(){JUDGE_V(TP,3V,4V);}'
    after=before.replace('3V','3.0V').replace('JUDGE_V','RELAY_ON(TP);JUDGE_V')
    got=apply_edits(before,after,before)
    assert '3.0V' in got and '3.0 V' not in got
