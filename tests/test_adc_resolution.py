import pandas as pd
import pytest
from flow_recipe import compile_recipe_rows
from program_gen.flow_kinds import compile_flow_rows
from program_gen.core.adc_test import compile_adc_test_plans,AdcTestCompileError


def compile_bits(bits,target="/"):
    labels=['CP NO','item','relay','sub','type','Recipe','OTP','UID','PUMP','mode','DAC bit','step','LINE','Bisection','PE','FV/FI','meas pin','low_range(%)','target','high_range(%)','UNIT','Hbin','Sbin','Vcc']
    record={k:'/' for k in labels};record.update({'CP NO':'CP3','item':'Adc_Test','sub':'ADC1','type':'verify','Recipe':'SWD_CAPTURE-ADC_JUDGE','mode':'swd','DAC bit':bits,'target':target,'FV/FI':'ADC1','Hbin':27,'Sbin':27,'Vcc':'VCC_TYP','OTP':'no','UID':'no','PUMP':'no','PE':'no'})
    flow=pd.DataFrame([record]);pattern=pd.DataFrame(columns=['item','addr','description','pattern'])
    return next(iter(compile_adc_test_plans(compile_flow_rows(flow,workbook_identity='w',source_sha256='s'),compile_recipe_rows(flow,pattern),flow,pd.DataFrame([{'ADC':'ADC1','Chanel':0,'force':0.3,'limit':64}]),pd.DataFrame([{'pin':'PA0','analog':'ADC1_IN0'}]),pd.DataFrame([{'CP num':'CP3','vcc typ':3.3,'SWD PIN':'PA13','GET PIN':'PA0'}])).values()))


@pytest.mark.parametrize('bits,code,low,high',[(10,93,29,157),(12,372,308,436),(16,5958,5894,6022)])
def test_flow_resolution_controls_code_limits_not_capture_storage(bits,code,low,high):
    phase=compile_bits(bits).phases[0];slot=phase.slots[0]
    assert (slot.expected_code,slot.low_limit,slot.high_limit)==(code,low,high)
    assert phase.capture.code_width_bits==bits
    assert phase.capture.word_width_bits==16


@pytest.mark.parametrize('bits',['', '/', None])
def test_unspecified_resolution_keeps_legacy_twelve_bits(bits):
    assert compile_bits(bits).phases[0].capture.code_width_bits==12


@pytest.mark.parametrize('bits',[0,17,10.5,'bad',True])
def test_invalid_resolution_is_blocked_before_generation(bits):
    with pytest.raises(AdcTestCompileError,match='ADC.RESOLUTION.INVALID'):compile_bits(bits)


@pytest.mark.parametrize('platform',['chroma','s100'])
def test_both_renderers_receive_ten_bit_limits(platform):
    import importlib
    from dataclasses import replace
    from tests.test_s100_firmware_test_renderer import _facts
    from program_gen.platform_program.facts import PinBinding
    plan=compile_bits(10)
    facts=replace(_facts('CP3'),platform=platform,pins=_facts('CP3').pins+(PinBinding('PA0','io',2,('2',)),PinBinding('PA13','io',3,('3',)),PinBinding('VCC4','pwr',4,('4',))))
    renderer=importlib.import_module('program_gen.platforms.'+platform+'.adc_test_renderer')
    body=renderer.render_adc_test(plan,'Adc_Test',27,facts).content
    if platform=='chroma':
        assert 'adc1_down[1]={29}' in body and 'adc1_up[1]={157}' in body
        assert 'J<16' in body
    else:
        assert 'DOWN_LIMIT=29, UP_LIMIT=157' in body
        assert 'C_COMPARE' in body


def test_adc_gui_does_not_clear_or_fix_the_resolution_field():
    from program_gen.core.flow_input import _specialized_fields
    model=_specialized_fields('ADC_TEST','swd',{'FV/FI':'ADC1'})
    assert 'DAC bit' not in model['fixedValues']
    assert 'DAC bit' not in model['clearFields']
    assert any(f['name']=='DAC bit' for f in model['fields'])


@pytest.mark.parametrize('scale,code',[(4096,2048),(16384,8192)])
def test_target_full_scale_drives_half_reference_code(scale,code):
    from program_gen.core.adc_test import _resolution_bits,_compile_slot
    bits=_resolution_bits('/',0,scale)
    assert _compile_slot(0,0,'PA0',(1.65,10),3.3,bits).expected_code==code


@pytest.mark.parametrize('target',[0,4095,16383,'bad',1.5])
def test_invalid_full_scale_is_not_silently_ignored(target):
    with pytest.raises(AdcTestCompileError,match='ADC.RESOLUTION.INVALID'):compile_bits('/',target)


def test_conflicting_resolution_columns_are_rejected():
    with pytest.raises(AdcTestCompileError,match='ADC.RESOLUTION.CONFLICT'):compile_bits(12,16384)


def test_keil_digital_target_stays_hl_in_gui():
    from program_gen.core.flow_input import _specialized_fields
    model=_specialized_fields('ADC_TEST','keil',{'FV/FI':'ADC1','Recipe':'RUN_SEQUENCE-JUDGE'})
    fields=[f for f in model['fields'] if f['name']=='target']
    assert len(fields)==1 and fields[0]['label']=='期望值'
