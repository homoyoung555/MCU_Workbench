import json
import pytest
from program_gen.core.debug_roundtrip import analyze_packages,compile_profile,profile_from_json,apply_profile,RoundtripConflict,_package
from tests.test_debug_roundtrip import BASE,TARGET,package,plan,source


def profile(text, files=None):
    original=package();edited=dict(package(text).files);edited.update(files or {})
    a=analyze_packages(original,_package(edited),TARGET)
    return compile_profile(a,[],{},'Incremental',scope='incremental')


def test_incremental_globals_flow_new_item_and_unrelated_generation_survive():
    edited=BASE.replace('int value[MAX_SITE];','int value[MAX_SITE];\nbool FLAG=true;')
    edited=edited.replace(' My_Verify ?', ' //My_Verify ?').replace(' Other_Test ?', ' New_Test ? : #C(5,6);\n Other_Test ?')
    edited+='\nNew_Test(){TEST_NUM=100; WAIT(5mS);}\n'
    p=profile_from_json(json.dumps(profile(edited)).encode())
    fresh=BASE.replace('WAIT(1mS)','WAIT(9mS)')
    result=source(apply_profile(plan(fresh),p))
    assert 'WAIT(9mS)' in result and 'bool FLAG=true;' in result
    assert '//My_Verify ?' in result and 'New_Test ?' in result and 'New_Test()' in result


def test_incremental_parameter_wait_and_local_conflict():
    p=profile(BASE.replace('POWER_ON(3.3V);','POWER_ON(3.3V); WAIT(20mS);').replace('0.9V','0.8V'))
    result=source(apply_profile(plan(BASE.replace('16,AVE','8,AVE')),p))
    assert '8,AVE' in result and 'WAIT(20mS)' in result and '0.8V' in result
    with pytest.raises(RoundtripConflict):apply_profile(plan(BASE.replace('0.9V','0.7V')),p)


def test_incremental_pin_change_and_unrelated_resource_survive():
    p=profile(BASE.replace('16,AVE','8,AVE'),{'pin.dec':b'TP PD9 SITE1\nUR_LDO=1=UR;'})
    r=apply_profile(plan(**{'keep.txt':'mother update'}),p)
    assert b'UR_LDO' in r.artifact('pin.dec').content and r.artifact('keep.txt').content==b'mother update'


def test_incremental_unknown_outer_change_is_not_silently_lost():
    with pytest.raises(ValueError):profile(BASE+'\n#define SOMETHING 42\n')


def test_incremental_second_cycle_retains_prior_changes():
    r=apply_profile(plan(),profile(BASE.replace('16,AVE','8,AVE')))
    b=_package({a.relative_path:a.content for a in r.artifacts});e=dict(b.files)
    e[b.program_path]=source(r).replace('WAIT(1mS)','WAIT(6mS)').encode()
    a=analyze_packages(b,_package(e),TARGET)
    p=compile_profile(a,[],{},'Second',scope='incremental')
    result=source(apply_profile(plan(),profile_from_json(json.dumps(p).encode())))
    assert '8,AVE' in result and 'WAIT(6mS)' in result


def test_incremental_instrument_step_and_resource_bytes():
    edited=BASE.replace('POWER_ON(3.3V);','POWER_ON(3.3V); FORCE_V_PPMU(TP,0V,,@32mA,,2mS); WAIT(20mS);')
    # Consecutive new steps without a unique existing-call anchor stay snapshots.
    p=profile(edited,{'pin.dec':b'TP PD9 SITE1\r\nUR_LDO=1=UR;\r\n'})
    q=profile_from_json(json.dumps(p).encode())
    r=apply_profile(plan(),q)
    assert r.artifact('pin.dec').content==b'TP PD9 SITE1\r\nUR_LDO=1=UR;\r\n'
    assert 'FORCE_V_PPMU(TP,0V,,@32mA,,2mS)' in source(r)


def test_typed_instrument_insertion_preserves_new_average_and_rejects_conflict():
    p=profile(BASE.replace('POWER_ON(3.3V);','POWER_ON(3.3V); FORCE_V_PPMU(TP,0V,,@32mA,,2mS);'))
    assert p['changes'][0]['mode']=='parameter'
    assert '8,AVE' in source(apply_profile(plan(BASE.replace('16,AVE','8,AVE')),p))
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(BASE.replace('POWER_ON(3.3V);','POWER_ON(3.3V); FORCE_V_PPMU(TP,1V,,@32mA,,2mS);')),p)


def test_incremental_forged_operation_does_not_load():
    p=profile(BASE.replace('16,AVE','8,AVE'))
    p['changes'][0]['before']='fake baseline'
    with pytest.raises(ValueError):profile_from_json(json.dumps(p).encode())


def test_dynamic_label_domain_missing_label_and_table_mutation():
    from program_gen.core.dynamic_pattern import expand_for_validation
    s='''F(){int command[1]={1}; char a[32],b[32];
sprintf(a,"P:s%02X_ST",command[i]);sprintf(b,"P:s%02X_SP",command[i]);
JUDGE_PAT(S:a,S:b);}'''
    checked,checks=expand_for_validation(s,{'P.pat':b's01_ST:\ns01_SP:\n'})
    assert checks and 'JUDGE_PAT(P:s01_ST' in checked
    with pytest.raises(ValueError):expand_for_validation(s,{'P.pat':b's01_ST:\n'})
    changed=s.replace('JUDGE_PAT(', 'command[0]=2; JUDGE_PAT(')
    checked,checks=expand_for_validation(changed,{'P.pat':b's01_ST:\ns01_SP:\n'})
    assert not checks and 'JUDGE_PAT(S:a' in checked
