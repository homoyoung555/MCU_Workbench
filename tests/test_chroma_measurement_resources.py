from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import patch

import pandas as pd
import pytest

from program_gen.core.result_export import ResultExportFormat, ResultExportModulePlan
from program_gen.core.standard_verify import (StandardVerifyStep, ShmooExecutionPlan,
    ShmooExecutionPoint, compile_standard_verify_plans)
from program_gen.core.verify_modules import JudgeMeasurementKind
from program_gen.core.measurement_resource import compile_measurement_target
from program_gen.platform_program.chroma import ChromaSkeletonSyntax
from program_gen.platform_program.facts import PinBinding, _compile_pin_bindings
from program_gen.platform_program.native_target import _plans_for_kind
from program_gen.render_plan import TargetKey
from program_gen.standard_verify_assembly import compile_standard_verify_assembly
from program_gen.typed_kind_registry import TypedKindContext
from tests.test_standard_trim_contribution import _schedule, _trim_spec
from tests.test_standard_verify_plan import _operation


def verify_plan():
    flow = pd.DataFrame([{}, {'Vcc':'VCC_TYP','relay':'/','UNIT':'V',
        'meas pin':'VREFP','FV/FI':'0uA','target':1.024,
        'low_range(%)':1.019,'high_range(%)':1.029}])
    operation=replace(_operation(1),item='Vrefbuf1p024')
    plan=compile_standard_verify_plans((operation,),{},flow)[1]
    export=ResultExportModulePlan('CP1:Vrefbuf1p024:RAW','VREFBUF1P024_EXPORT',1,
        'VREFP',ResultExportFormat.RAW,'double')
    return replace(plan,steps=(*plan.steps,StandardVerifyStep('EXPORT',2,module_plan=export)))


def facts(kind='pwr'):
    return NS(platform='chroma',cp='CP1',pins=(PinBinding('VCC6','pwr',2,('603',)),
        PinBinding('VREFP',kind,3,('600',))),force_rails=('VCC6','VREFP'),
        kp_channel=None,clk_pin='PD9')


def render(plan, platform_facts, *, precompiled=False):
    if not precompiled:
        plan=compile_measurement_target({}, {plan.row:plan},platform_facts).standard_verify_plans[plan.row]
    schedule=_schedule(_trim_spec(item=plan.item,cp=plan.cp,flow_row_index=plan.row))
    compilation=NS(require_success=lambda:None,
        for_cp=lambda cp:NS(canonical_schedule=schedule))
    context=TypedKindContext(compilation,TargetKey('chroma','CP1','production','V_TEST_CP1'),
        platform_facts,None)
    return compile_standard_verify_assembly((plan,),context).bodies[0].fragment.content.decode('gbk')


def test_actual_target_resource_controls_complete_verify_and_export_session():
    plan=verify_plan()
    body=render(plan,facts())
    assert 'POWER_ON_MEASURE_VREFP(VCC_TYP);' in body
    assert 'FORCE_I_MLDPS(VREFP, 0uA,' in body
    assert 'JUDGE_V_MLDPS(VREFP, 1.019V, 1.029V,' in body
    assert 'RESULT_MLDPS(SOCKET, VREFP)' in body
    assert 'OFF,2mS);' in body
    assert 'PPMU' not in body
    # A target projection must not poison the product plan reused by IO targets.
    assert 'JUDGE_V_PPMU' in render(plan,facts('io'))


def test_io_measurement_retains_existing_ppmu_session_and_export():
    body=render(verify_plan(),facts('io'))
    assert 'POWER_ON(VCC_TYP);' in body
    assert 'RELAY_ON(VREFP,PPMU_PDCL,2mS);' in body
    assert 'JUDGE_V_PPMU(VREFP, 1.019V, 1.029V,' in body
    assert 'RESULT_PIN(SOCKET, VREFP)' in body
    assert 'MLDPS' not in body


def test_unknown_target_measurement_pin_is_rejected_before_rendering():
    card=facts()
    card.pins=card.pins[:1]
    with pytest.raises(ValueError,match='MEASUREMENT.PIN.MISSING'):
        render(verify_plan(),card)


def test_mixed_resources_cannot_silently_use_one_analog_instrument():
    plan=verify_plan()
    judge=plan.steps[1]
    measurement=replace(judge.module_plan.measurement,pin='VREFP+VCC6')
    plan=replace(plan,steps=(plan.steps[0],replace(judge,module_plan=replace(
        judge.module_plan,measurement=measurement))))
    card=facts('io')
    with pytest.raises(ValueError,match='MEASUREMENT.RESOURCE.MIXED'):
        render(plan,card)


def test_measurement_power_helper_never_forces_the_dut_output_to_vcc():
    card=facts()
    card.measurement_power_helpers=compile_measurement_target({}, {1:verify_plan()},card).power_on_helpers
    power=ChromaSkeletonSyntax(card,())._power()
    start=power.index('POWER_ON_MEASURE_VREFP(double vccVolt)')
    helper=power[start:]
    assert 'FORCE_V_MLDPS(VCC6,vccVolt,' in helper
    assert 'FORCE_V_MLDPS(VCC6+VREFP,vccVolt,' not in helper
    assert 'FORCE_V_MLDPS(VREFP,vccVolt,' not in helper


def test_lower_assembly_uses_precompiled_target_without_reading_channel_facts():
    plan=verify_plan()
    compiled=compile_measurement_target({}, {plan.row:plan},facts())
    catalogs=NS(standard_verify_plans={plan.row:plan},
        measurement_target_plans={'chroma:cp1:production':compiled})
    bound,=_plans_for_kind(catalogs,'STANDARD_VERIFY','chroma','CP1',variant='production')
    # Deliberately contradictory lower facts must never override upper decisions.
    with patch('program_gen.core.measurement_resource._compile_mldps_force',
            side_effect=AssertionError('lower renderer parsed FORCE again')):
        body=render(bound,facts('io'),precompiled=True)
    assert 'JUDGE_V_MLDPS' in body
    assert 'RESULT_MLDPS' in body


def test_target_variant_case_never_bypasses_precompiled_resource():
    plan=verify_plan()
    compiled=compile_measurement_target({}, {plan.row:plan},facts())
    catalogs=NS(standard_verify_plans={plan.row:plan},
        measurement_target_plans={'chroma:cp1:production':compiled})
    bound,=_plans_for_kind(catalogs,'STANDARD_VERIFY','chroma','CP1',variant='PRODUCTION')
    assert bound.steps[1].module_plan.measurement.resource.value=='MLDPS'


def test_every_shmoo_point_gets_its_precompiled_measurement_power_helper():
    plan=verify_plan()
    second=replace(plan.steps[1],module_plan=replace(plan.steps[1].module_plan,
        measurement=replace(plan.steps[1].module_plan.measurement,pin='VREFQ')))
    points=(ShmooExecutionPoint(1,3,0,'0','first',plan.steps[:2]),
        ShmooExecutionPoint(2,4,1,'1','second',(plan.steps[0],second)))
    plan=replace(plan,shmoo=ShmooExecutionPlan('ENTER',0,1,0,False,points))
    card=facts()
    card.pins=(*card.pins,PinBinding('VREFQ','pwr',4,('601',)))
    card.force_rails=(*card.force_rails,'VREFQ')
    compiled=compile_measurement_target({}, {plan.row:plan},card)
    assert {helper.name for helper in compiled.power_on_helpers}=={
        'POWER_ON_MEASURE_VREFP','POWER_ON_MEASURE_VREFQ'}


def test_overrange_mldps_current_is_rejected_in_upper_compilation():
    plan=verify_plan()
    judge=plan.steps[1]
    measurement=replace(judge.module_plan.measurement,kind=JudgeMeasurementKind.CURRENT,
        force='1V',unit='A',low_limit=1.9,high_limit=2)
    plan=replace(plan,steps=(plan.steps[0],replace(judge,module_plan=replace(
        judge.module_plan,measurement=measurement))))
    with pytest.raises(ValueError,match='MLDPS.CURRENT.RANGE'):
        compile_measurement_target({}, {plan.row:plan},facts())


def test_nanoamp_limits_are_compiled_before_mldps_rendering():
    plan=verify_plan()
    judge=plan.steps[1]
    measurement=replace(judge.module_plan.measurement,kind=JudgeMeasurementKind.CURRENT,
        force='1V',unit='nA',low_limit=98,high_limit=102)
    plan=replace(plan,steps=(plan.steps[0],replace(judge,module_plan=replace(
        judge.module_plan,measurement=measurement))))
    compiled=compile_measurement_target({}, {plan.row:plan},facts())
    settings=compiled.standard_verify_plans[plan.row].steps[1].module_plan.measurement.mldps_settings
    assert settings.current_range=='@5uA'
    assert 'JUDGE_I_MLDPS(VREFP, 98nA, 102nA,' in render(
        compiled.standard_verify_plans[plan.row],facts(),precompiled=True)


@pytest.mark.parametrize('pad,trace,expected',[
    ('VREFP','1','PPMU'),('VREFP','600F','MLDPS'),('ANALOG','600F0','MLDPS')])
def test_upper_resource_decision_follows_pin_dec_channel_not_pad_name(pad,trace,expected):
    card=facts()
    pins=_compile_pin_bindings('chroma',pd.DataFrame([{
        'Trace':trace,'E/C(Pad Name)':pad,'Site':1,'X [um]':1,'Y [um]':1}]),'PD7',1)
    card.pins=(card.pins[0],*pins)
    plan=verify_plan()
    judge=plan.steps[1]
    plan=replace(plan,steps=(plan.steps[0],replace(judge,module_plan=replace(
        judge.module_plan,measurement=replace(judge.module_plan.measurement,pin=pad)))))
    compiled=compile_measurement_target({}, {plan.row:plan},card)
    assert compiled.standard_verify_plans[plan.row].steps[1].module_plan.measurement.resource.value==expected



def test_os_voltage_result_uses_the_numeric_mldps_api_before_judgement():
    from program_gen.platforms.chroma.os_renderer import render_os_body
    from program_gen.os_assembly import OsRenderContext
    plan=NS(item='os_test',cp='CP1',relay=None)
    context=OsRenderContext(False,('VREFP',),'VREFP',(((0,), 'F0/S0'),))
    body=render_os_body(plan,context=context,test_number=100)
    assert 'vmeas[SOCKET]=RESULT_MLDPS(SOCKET,VREFP);' in body
    assert 'JUDGE_VARIABLE_MS(vmeas' in body
    assert 'RESULT_MLDPS_EX' not in body
