from flow_recipe import parse_recipe

def test_explicit_new_power_session():
    assert parse_recipe('RUN_SEQUENCE(SESSION=NEW)-JUDGE')[0].named_parameter('SESSION')=='NEW'


def test_legacy_tail_does_not_append_a_zero_bit():
    import re
    from program_gen.core.run_sequence import SendCodeAction
    from program_gen.core.sequence_reverse import _pattern
    from program_gen.platforms.chroma.firmware_test_renderer import generate_send_code_resource
    action=SendCodeAction('PD10',1,True,True)
    resource=generate_send_code_resource(action)
    name='PD10_Trigger_Send_Legacy'
    decoded=_pattern(name+':S01_ST',name+':S01_SP',{resource.relative_path:resource.content})
    assert decoded==('legacy_step',('PD10',),'1')
    segment=resource.content.decode().split('S01_ST:')[1].split('S01_SP:')[0]
    assert len(re.findall(r'\*[01]\*',segment))==12
    assert '*1*RPT 502;' in segment


def test_new_sessions_render_on_both_platforms():
    from dataclasses import replace
    from tests.test_s100_firmware_test_renderer import _facts,_keil
    from program_gen.core.firmware_test import FirmwareTestPlan,_execution_steps_for
    from program_gen.platforms.s100.firmware_test_renderer import render_firmware_test as s100
    from program_gen.platforms.chroma.firmware_test_renderer import render_firmware_test as chroma
    first=replace(_keil(row=1),new_power_session=True)
    second=replace(_keil(row=2),new_power_session=True)
    phases=(first,second)
    plan=FirmwareTestPlan('CP1','Demo','FIRMWARE_RUN_TEST',phases,_execution_steps_for('FIRMWARE_RUN_TEST',phases))
    assert len(plan.execution_steps)==2
    result=s100(plan,'Demo',1,_facts('CP1')).content
    assert result.count('CALL_MACRO POWER_ON')==2

    from program_gen.platform_program.facts import PinBinding
    cf=replace(_facts('CP1'),platform='chroma',pins=_facts('CP1').pins+(PinBinding('PA13','io',2,('2',)),PinBinding('PA11','io',3,('3',))))
    assert chroma(plan,'Demo',1,cf).content.count('POWER_ON(')==2


def test_unknown_or_modified_clock_blocks_step_projection():
    from gui.roundtrip_projection import timing_contract_200ns
    source='TIME FSCLK_TYP=200nS; setup(){RATEN(TS1,FSCLK_TYP);}'
    assert timing_contract_200ns(source)
    assert not timing_contract_200ns(source.replace('200nS','100nS'))
    assert not timing_contract_200ns(source+'test(){FSCLK_TYP=100nS;}')
