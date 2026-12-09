from types import SimpleNamespace as NS
import pandas as pd
import pytest


def test_groups_come_from_trace_suffix_not_site_parity():
    from program_gen.core.kp_groups import compile_kp_groups
    frame=pd.DataFrame({'Site':[1,2,3,4],'Trace':['51F1','52F0','51F0','52F1']})
    assert compile_kp_groups(frame,4)==(('F0',(1,2)),('F1',(0,3)))
    assert compile_kp_groups(pd.DataFrame({'Site':[1,2],'Trace':['51F','52F']}),2)==()
    with pytest.raises(ValueError):compile_kp_groups(pd.DataFrame({'Site':[1,2],'Trace':['51F0','52F']}),2)


def test_same_site_conflicting_sides_are_rejected():
    from program_gen.core.kp_groups import compile_kp_groups
    with pytest.raises(ValueError):compile_kp_groups(pd.DataFrame({'Site':[1,1],'Trace':['51F0','52F1']}),1)
    with pytest.raises(ValueError):compile_kp_groups(pd.DataFrame({'Site':[1.5],'Trace':['51F0']}),1)


def test_kp_detection_uses_channels_for_any_stage():
    from program_gen.platform_program.facts import _has_kp_relay
    frame=pd.DataFrame({'Trace':['51F0','51F1']})
    assert _has_kp_relay('chroma','ANY_STAGE',2,frame)
    assert _has_kp_relay('chroma','CP2',2,frame)
    assert not _has_kp_relay('s100','CP2',2,frame)


def test_explicit_current_range_and_limit_are_independent_of_judge():
    from program_gen.core.current_cases import compile_case_settings
    s=compile_case_settings({'I range':'2.5mA','I clamp':'2.4mA','V range':'6V'},low=0.5,high=10000,unit='uA')
    assert s.current_range=='2.5mA' and s.current_clamp=='2.4mA' and s.warnings
    s=compile_case_settings({},low=0,high=20,unit='mA')
    assert s.current_range=='25mA' and s.range_source=='auto'
    with pytest.raises(ValueError):compile_case_settings({'I range':'2.5mA','I clamp':'3mA'},low=0,high=1,unit='mA')
    with pytest.raises(ValueError):compile_case_settings({'I range':'17mA'},low=0,high=1,unit='mA')


def test_recipe_loop_flag_is_explicit():
    from flow_recipe import parse_recipe
    assert parse_recipe('RUN_SEQUENCE(SESSION=NEW,CASES=LOOP)-JUDGE')[0].named_parameter('CASES')=='LOOP'


def compiled_cases():
    from program_gen.core.firmware_test import KeilPhase,FirmwareTestPlan
    from program_gen.core.firmware_force import SupplyForceAction
    from program_gen.core.firmware_judge import ScalarMeasurementJudgePlan
    from program_gen.core.verify_modules import JudgeMeasurementKind
    from program_gen.core.run_sequence import LevelSequenceAction,SendCodeAction,WaitAction
    from program_gen.core.current_cases import compile_current_case_loop
    op=NS(name='RUN_SEQUENCE',named_parameter=lambda n:'LOOP' if n=='CASES' else None)
    phases=[]
    for i in range(2):
        judge=ScalarMeasurementJudgePlan(JudgeMeasurementKind.CURRENT,'VCC6',0.5,1000,'uA','CASE_'+str(i),None)
        phases.append(KeilPhase(i,judge.sub,None,'VCC_MAX',(op,),
            (LevelSequenceAction('P0','LHLHL',5000000,True),SendCodeAction('P0',1,True,True),SendCodeAction('P0',13,True,True),SendCodeAction('P0',i,True,True),SupplyForceAction('VCC6','VCC_MAX',2.4,'mA'),WaitAction(50)),judge,new_power_session=True))
    plan=FirmwareTestPlan('ANY_STAGE','AnyItem','FIRMWARE_RUN_TEST',tuple(phases),tuple(phases))
    flow=pd.DataFrame([{'I range':'2.5mA','I clamp':'2.4mA','trigger PAT':'MyTrig','send PAT':'MySend','send label':'s'}]*2)
    return plan,flow,compile_current_case_loop(plan,flow)


def test_compiler_owns_cases_and_requires_explicit_consistent_rows():
    from dataclasses import replace
    from program_gen.core.current_cases import compile_current_case_loop
    plan,flow,loop=compiled_cases()
    assert loop.cases[1].codes==(1,13,1)
    assert loop.cases[1].settings.current_clamp=='2.4mA'
    with pytest.raises(ValueError,match='MIXED'):
        compile_current_case_loop(replace(plan,phases=(plan.phases[0],replace(plan.phases[1],operations=()))),flow)
    with pytest.raises(ValueError,match='CONTRACT'):
        compile_current_case_loop(replace(plan,phases=(plan.phases[0],replace(plan.phases[1],power_profile='VCC_TYP'))),flow)


def test_generated_loop_roundtrips_waveforms_ranges_and_trace_groups():
    from program_gen.platforms.chroma.current_case_renderer import render_current_cases
    from program_gen.core.current_case_reverse import decode_current_cases
    _,_,loop=compiled_cases()
    facts=NS(pins=(NS(name='VCC6',kind='pwr'),NS(name='P0',kind='io')),kp_channel='KP',site_count=4,kp_site_groups=(('F0',(1,2)),('F1',(0,3))))
    rendered=render_current_cases(loop,'AnyItem',facts)
    source='\n'.join(s for _,s in rendered.helpers)+rendered.content
    files={'pat/'+name+'.pat':r.content for name,r in zip(('MyTrig','MySend'),rendered.resources)}
    decoded=decode_current_cases('AnyItem',source,files)
    assert decoded['site_groups']==[[1,2],[0,3]]
    assert decoded['cases'][1]['codes']==[1,13,1]
    assert decoded['cases'][0]['I range']=='2.5mA'
    assert decoded['trigger']=={'pin':'P0','step':'LHLHL-5000000ns'}
    assert decoded['legacy'] and decoded['send_label']=='s'
    assert source.count('MEAS_I_MLDPS(')==1
    with pytest.raises(ValueError,match='EXTRA_ACTION'):
        decode_current_cases('AnyItem',source.replace('POWER_OFF();','WAIT(1mS);POWER_OFF();'),files)
    with pytest.raises(ValueError,match='COMMAND_COUNT'):
        decode_current_cases('AnyItem',source.replace('index<3','index<2'),files)
    with pytest.raises(ValueError,match='KP_GROUP_MISSING'):
        render_current_cases(loop,'AnyItem',NS(**dict(vars(facts),kp_site_groups=())))


def test_modified_generated_helper_projects_back_to_its_flow_item(monkeypatch):
    import base64
    from gui.roundtrip_current_cases import extend_current_cases
    from program_gen.platforms.chroma.current_case_renderer import render_current_cases
    _,_,loop=compiled_cases()
    facts=NS(pins=(NS(name='VCC6',kind='pwr'),NS(name='P0',kind='io')),kp_channel=None,site_count=1,kp_site_groups=())
    rendered=render_current_cases(loop,'AnyItem',facts)
    helper=rendered.helpers[0][1].replace('50mS','60mS')
    files={'pat/'+n+'.pat':r.content for n,r in zip(('MyTrig','MySend'),rendered.resources)}
    files['P.pln']=(helper+rendered.content).encode()
    monkeypatch.setattr('program_gen.core.debug_roundtrip._package',lambda f:NS(text=f['P.pln'].decode()))
    monkeypatch.setattr('program_gen.core.debug_incremental.replay',lambda p,c:files)
    monkeypatch.setattr('gui.roundtrip_projection.timing_contract_200ns',lambda t:True)
    labels=['CP NO','item','sub','type','mode','Hbin','Sbin','Recipe','step','Vcc','FV/FI','meas pin','UNIT','low_range(%)','high_range(%)','target']
    rows=[[{'value':l,'editable':False} for l in labels]]
    for _ in range(2):
        values=dict(zip(labels,['ANY_STAGE','AnyItem','case','verify','keil',1,1]))
        rows.append([{'value':values.get(l),'editable':True} for l in labels])
    editor=NS(by_name={'FLOW':{'columns':[{'label':l} for l in labels],'rows':rows,'maxRow':3,'appendableRows':[2]}})
    change={'id':'helper-change','kind':'function','name':'AnyItem_Cases','before':rendered.helpers[0][1],'after':helper}
    profile={'target':{'cp':'ANY_STAGE'},'changes':[change],'baseFiles':{'P.pln':base64.b64encode(files['P.pln']).decode()}}
    blank=lambda:dict(changes=[],consumed=[],unresolved=[],projections=[])
    result=extend_current_cases(editor,profile,blank())
    assert result['consumed']==['helper-change']
    assert result['projections'][0]['caseOwner']=='AnyItem'
    assert [c['wait_ms'] for c in result['projections'][0]['currentCases']['cases']]==[60,60]
    assert sum(c['value'].endswith('-F-W60') for c in result['changes'])==2
    files['P.pln']=files['P.pln'].replace(b'POWER_OFF();',b'WAIT(1mS);POWER_OFF();')
    rejected=extend_current_cases(editor,profile,blank())
    assert not rejected['changes'] and not rejected['consumed'] and rejected['unresolved']
