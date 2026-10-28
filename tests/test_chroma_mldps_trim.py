"""Native Trim selects analog mechanics from its typed channel resource."""

from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from program_gen.core.measurement_resource import MeasurementResource, bind_trim_measurement, compile_trim_ppmu_force
from program_gen.platform_program.facts import PinBinding
from program_gen.core.trim_spec import DacAdjustment, TrimOperation
from program_gen.standard_trim.contracts import compile_standard_trim_contracts
from program_gen.standard_trim.function_blocks import render_standard_trim
from tests.test_standard_trim_contribution import (
    CHROMA_TARGET,
    S100_TARGET,
    _schedule,
    _trim_spec,
)


def _spec(family="VOLTAGE", resource=MeasurementResource.MLDPS, *, adjust=False):
    unit, force, target = {
        "VOLTAGE": ("V", "0uA", 0.8),
        "CURRENT": ("uA", "0.8V", 1.0),
        "FREQUENCY": ("KHz", "0uA", 1000.0),
    }[family]
    spec = _trim_spec()
    measurement = replace(
        spec.measurement,
        family=family,
        unit=unit,
        force=force,
        target=target,
        resource=resource,
        sample_timeout_value=50,
        sample_timeout_unit="mS",
        search_low_limit=target * 0.9,
        search_high_limit=target * 1.1,
    )
    measurement = replace(measurement,ppmu_settings=compile_trim_ppmu_force(measurement))
    if adjust:
        operations = (*spec.operations[:-1], TrimOperation("DAC_ADJ"), spec.operations[-1])
        return replace(
            spec, measurement=measurement, operations=operations,
            adjust=DacAdjustment("<", target, 1),
        )
    return replace(spec, measurement=measurement)


def _blocks(spec, target=CHROMA_TARGET):
    if target.platform == 'chroma' and spec.measurement.resource == MeasurementResource.MLDPS:
        spec = bind_trim_measurement(spec,SimpleNamespace(platform='chroma',cp=spec.cp,
            pins=(PinBinding(spec.measurement.pin,'pwr',2,('600',)),),force_rails=('VCC','VREF')))
    return tuple(
        fragment.content.decode("utf-8")
        for fragment in render_standard_trim(spec, target, _schedule(spec))
    )


def test_measurement_contract_preserves_typed_resource():
    assert compile_standard_trim_contracts(_spec()).measurement.resource is MeasurementResource.MLDPS


def test_voltage_search_and_final_judge_use_mldps_in_both_variants():
    for block in _blocks(_spec()):
        assert "  POWER_ON_MEASURE_VREF(VCC_TYP);" in block
        assert "FORCE_I_MLDPS(VREF, 0uA,@25mA,@6V,6V,NORM,ON,2mS);" in block
        assert "MEAS_V_MLDPS(VREF,2mS,16,AVE,50mS);" in block
        assert "trimValue[SOCKET] = RESULT_MLDPS(SOCKET, VREF);" in block
        assert "JUDGE_V_MLDPS(VREF, -2V, 2V, 2mS,16,AVE,50mS,,);" in block
        release = "FORCE_V_MLDPS(VREF,0V,@6V,@500mA,100mA,NORM,OFF,2mS);"
        assert release in block
        assert block.index("JUDGE_PAT(exit_fbist_mode") < block.index(release) < block.index("POWER_OFF();")
        assert "PPMU" not in block
        assert "RESULT_PIN(SOCKET, VREF)" not in block


def test_current_search_uses_mldps_current_range_and_preserves_microamp_scaling():
    for block in _blocks(_spec("CURRENT")):
        assert "  POWER_ON(VCC_TYP);" in block
        assert "FORCE_V_MLDPS(VREF, 0.8V,@6V,@5uA,5e-06A,NORM,ON,2mS);" in block
        assert "MEAS_I_MLDPS(VREF,2mS,16,AVE,50mS);" in block
        assert "trimValue[SOCKET] = RESULT_MLDPS(SOCKET, VREF)*1000000; //uA" in block
        assert "JUDGE_I_MLDPS(VREF, -2uA, 2uA, 2mS,16,AVE,50mS,,);" in block
        assert "PPMU" not in block


def test_current_force_range_uses_measurement_limits():
    spec = _spec("CURRENT", adjust=True)
    spec = replace(spec, measurement=replace(
        spec.measurement, target=100, low_limit=98, high_limit=102,
    ))
    for block in _blocks(spec):
        force = "FORCE_V_MLDPS(VREF, 0.8V,@6V,@250uA,0.0001224A,NORM,ON,2mS);"
        assert block.count(force) == 3  # Search, adjustment, and final judge.


@pytest.mark.parametrize("family", ("VOLTAGE", "CURRENT"))
def test_optional_adjustment_reads_same_resource_in_both_variants(family):
    for block in _blocks(_spec(family, adjust=True)):
        assert "tempValue[SOCKET] = RESULT_MLDPS(SOCKET, VREF);" in block
        assert f"MEAS_{'V' if family == 'VOLTAGE' else 'I'}_MLDPS" in block
        assert "RESULT_PIN(SOCKET, VREF)" not in block
        assert "PPMU" not in block


@pytest.mark.parametrize("family", ("VOLTAGE", "CURRENT", "FREQUENCY"))
@pytest.mark.parametrize("adjust", (False, True))
def test_s100_output_is_resource_independent(family, adjust):
    assert _blocks(_spec(family, adjust=adjust), S100_TARGET) == _blocks(
        _spec(family, MeasurementResource.PPMU, adjust=adjust), S100_TARGET
    )


@pytest.mark.parametrize("adjust", (False, True))
def test_frequency_output_is_resource_independent(adjust):
    assert _blocks(_spec("FREQUENCY", adjust=adjust)) == _blocks(
        _spec("FREQUENCY", MeasurementResource.PPMU, adjust=adjust)
    )


# Unaffected PPMU voltage/frequency and S100 paths keep their original bytes.
# Chroma CURRENT is intentionally changed by the Trim current-range bug fix.
@pytest.mark.parametrize("family,target,expected", (
    ("VOLTAGE", CHROMA_TARGET, "3538c520a170007dc72e19ee9eb797a3cfccb01c6f8051861560929c08417440"),
    ("FREQUENCY", CHROMA_TARGET, "ae2381422db875bdc9b74e0f0b8850b6d1e224044d57d72b75495bb527043a57"),
    ("VOLTAGE", S100_TARGET, "c963b58fef223f8f34512434c04f70f72a64ceca9e134bbfe6fe3d0b437c1277"),
    ("CURRENT", S100_TARGET, "0a28bb9d208a5a9845915cf15d264a063d3ba4c7e8e4d4f4458448265c3f31fc"),
    ("FREQUENCY", S100_TARGET, "50c392e4220c97722c9ea5be323e606090e609d100d0169dcb3bcb5514f50291"),
))
def test_existing_ppmu_and_s100_bytes_are_unchanged(family, target, expected):
    content = "".join(_blocks(_spec(family, MeasurementResource.PPMU), target))
    assert sha256(content.encode("utf-8")).hexdigest() == expected


def test_ppmu_current_range_covers_the_typed_limits_in_both_variants():
    for body in _blocks(_spec("CURRENT", MeasurementResource.PPMU)):
        assert "FORCE_V_PPMU(VREF, 0.8V, ,@20uA," in body
        assert "FORCE_V_PPMU(VREF, 0.8V, ,@2uA," not in body
