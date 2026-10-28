"""Bind analog measurements to the same channel facts used by the pin map."""

from dataclasses import dataclass, replace
from enum import Enum
from types import MappingProxyType
import math
import re


class MeasurementResourceError(ValueError):
    pass


class MeasurementResource(str, Enum):
    PPMU = 'PPMU'
    MLDPS = 'MLDPS'


@dataclass(frozen=True)
class MldpsForcePlan:
    current_range: str
    current_clamp: str | None = None
    voltage_range: str = '@6V'
    voltage_compliance: str = '6V'


@dataclass(frozen=True)
class PpmuForcePlan:
    search_current_range: str
    final_current_range: str
    result_multiplier: float = 1.0
    error: str | None = None


def compile_trim_ppmu_force(measurement):
    """Compile Chroma mechanics once from typed FLOW measurement facts.

    Unsupported PPMU ranges remain target-scoped: a later MLDPS binding can
    legitimately support a current above the PPMU's 32 mA limit.
    """
    family = _family(measurement)
    if family == 'FREQUENCY':
        return None
    multiplier = {'na':1e9, 'ua':1e6, 'ma':1e3, 'a':1}.get(measurement.unit.casefold(),1.0)
    try:
        if family == 'VOLTAGE':
            match = re.fullmatch(r'\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(nA|uA|mA|A)\s*', measurement.force, re.I)
            if not match:
                raise MeasurementResourceError(f'PPMU.FORCE.CURRENT: {measurement.force}')
            token = _ppmu_range(_amps(*match.groups()))
            return PpmuForcePlan(token, token)
        from program_gen.core.encoding import calc_limit
        low = calc_limit(measurement.target, measurement.low_limit, measurement.high_limit, True)
        high = calc_limit(measurement.target, measurement.low_limit, measurement.high_limit, False)
        final = max(_amps(low, measurement.unit), _amps(high, measurement.unit))
        search = max(final, _amps(measurement.search_low_limit, measurement.unit),
                     _amps(measurement.search_high_limit, measurement.unit))
        multiplier = {'na':1e9, 'ua':1e6, 'ma':1e3, 'a':1}[measurement.unit.casefold()]
        return PpmuForcePlan(_ppmu_range(search), _ppmu_range(final), multiplier)
    except (ValueError, KeyError, TypeError) as exc:
        return PpmuForcePlan('', '', result_multiplier=multiplier, error=str(exc))


def _ppmu_range(amplitude):
    if not math.isfinite(amplitude):
        raise MeasurementResourceError('PPMU.CURRENT.NONFINITE')
    # Match the established Chroma range policy: a boundary selects the next tier.
    for ceiling, token in ((2e-6,'@2uA'),(20e-6,'@20uA'),(200e-6,'@200uA'),
                           (.002,'@2mA'),(.032,'@32mA')):
        if amplitude < ceiling and not math.isclose(amplitude, ceiling, rel_tol=1e-12, abs_tol=0):
            return token
    raise MeasurementResourceError(f'PPMU.CURRENT.RANGE: {amplitude} A exceeds 32mA')


def _amps(value, unit):
    scales = {'na':1e-9,'ua':1e-6,'ma':1e-3,'a':1}
    if unit.casefold() not in scales:
        raise MeasurementResourceError(f'MLDPS.CURRENT.UNIT: {unit}')
    return abs(float(value))*scales[unit.casefold()]


def _current_range(amplitude, *, force=False):
    tiers = ((.025,'@25mA'),(.5,'@500mA'),(1,'@1A')) if force else (
        (5e-6,'@5uA'),(25e-6,'@25uA'),(250e-6,'@250uA'),
        (.0025,'@2.5mA'),(.025,'@25mA'),(.5,'@500mA'),(1,'@1A'))
    for ceiling,name in tiers:
        if amplitude <= ceiling:
            return name
    raise MeasurementResourceError(f'MLDPS.CURRENT.RANGE: {amplitude} A exceeds 1 A')


def _compile_mldps_force(measurement):
    if _family(measurement) == 'VOLTAGE':
        match = re.fullmatch(r'\s*([+-]?[\d.]+)\s*(nA|uA|mA|A)\s*',measurement.force,re.I)
        if not match:
            raise MeasurementResourceError(f'MLDPS.FORCE.CURRENT: {measurement.force}')
        return MldpsForcePlan(_current_range(_amps(*match.groups()),force=True))
    low,high = measurement.low_limit,measurement.high_limit
    if hasattr(measurement,'target'):
        from program_gen.core.encoding import calc_limit
        low = calc_limit(measurement.target,low,high,True)
        high = calc_limit(measurement.target,measurement.low_limit,measurement.high_limit,False)
    amplitude = max(_amps(low,measurement.unit),_amps(high,measurement.unit))
    _current_range(amplitude)
    clamp = min(max(amplitude*1.2,5e-6),1)
    return MldpsForcePlan(_current_range(clamp),f'{clamp:g}A')


@dataclass(frozen=True)
class MeasurementPowerOnPlan:
    name: str
    force_rails: tuple[str, ...]
    isolated_pin: str


@dataclass(frozen=True)
class TargetMeasurementPlans:
    trim_specs: object
    standard_verify_plans: object
    power_on_helpers: tuple[MeasurementPowerOnPlan, ...] = ()
    error: str | None = None


def _family(measurement):
    family = getattr(measurement, 'family', getattr(measurement, 'kind', ''))
    return getattr(family, 'value', family)


def resource_for_pin(facts, pin):
    # ProductCompiler supplies compiled PIN DEC facts. Standalone module
    # renderers without a target retain their existing PPMU contract.
    pins = getattr(facts, 'pins', None)
    if pins is None:
        return MeasurementResource.PPMU
    by_name = {binding.name.casefold(): binding for binding in pins}
    names = tuple(name.strip() for name in pin.split('+'))
    missing = next((name for name in names if name.casefold() not in by_name), None)
    if missing is not None:
        raise MeasurementResourceError(f'MEASUREMENT.PIN.MISSING: {facts.cp}/{missing}')
    kinds = {by_name[name.casefold()].kind for name in names}
    if len(kinds) != 1:
        raise MeasurementResourceError(f'MEASUREMENT.RESOURCE.MIXED: {facts.cp}/{pin}')
    if kinds == {'pwr'}:
        if len(names) != 1:
            raise MeasurementResourceError(f'MEASUREMENT.MLDPS.GROUP_UNSUPPORTED: {pin}')
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',pin):
            raise MeasurementResourceError(f'MEASUREMENT.PIN.INVALID: {pin}')
        return MeasurementResource.MLDPS
    if kinds != {'io'}:
        raise MeasurementResourceError(f'MEASUREMENT.RESOURCE.UNSUPPORTED: {facts.cp}/{pin}')
    return MeasurementResource.PPMU


def _bind_measurement(measurement, facts):
    if _family(measurement) == 'FREQUENCY':
        return measurement
    resource = resource_for_pin(facts, measurement.pin)
    settings = _compile_mldps_force(measurement) if resource == MeasurementResource.MLDPS else None
    if resource == MeasurementResource.PPMU and hasattr(measurement, 'ppmu_settings') and hasattr(measurement, 'target'):
        ppmu = measurement.ppmu_settings or compile_trim_ppmu_force(measurement)
        if ppmu.error:
            raise MeasurementResourceError(ppmu.error)
        measurement = replace(measurement, ppmu_settings=ppmu)
    return replace(measurement,resource=resource,mldps_settings=settings)


def bind_trim_measurement(spec, facts):
    if str(facts.platform).casefold() != 'chroma':
        return spec
    return replace(spec, measurement=_bind_measurement(spec.measurement, facts))


def bind_verify_measurements(plan, facts):
    if str(facts.platform).casefold() != 'chroma':
        return plan

    def bind_steps(steps):
        bound = []
        for step in steps:
            module = step.module_plan
            if step.module == 'JUDGE' and module is not None:
                module = replace(module, measurement=_bind_measurement(module.measurement, facts))
            elif step.module == 'EXPORT' and module is not None:
                module = replace(module, resource=resource_for_pin(facts, module.source_pin))
            bound.append(replace(step, module_plan=module))
        return tuple(bound)

    shmoo = plan.shmoo
    if shmoo is not None:
        shmoo = replace(shmoo, points=tuple(
            replace(point, steps=bind_steps(point.steps)) for point in shmoo.points))
    return replace(plan, steps=bind_steps(plan.steps), shmoo=shmoo)


def compile_measurement_target(trim_specs, verify_plans, facts):
    """Called by ProductCompiler; renderers receive these finished plans only."""
    trims = {row:bind_trim_measurement(plan,facts) for row,plan in trim_specs.items()
        if plan.cp.casefold() == facts.cp.casefold()}
    verifies = {row:bind_verify_measurements(plan,facts) for row,plan in verify_plans.items()
        if plan.cp.casefold() == facts.cp.casefold()}
    measurements = [plan.measurement for plan in trims.values()]
    measurements += [step.module_plan.measurement for plan in verifies.values()
        for step in plan.steps if step.module == 'JUDGE' and step.module_plan is not None]
    measurements += [step.module_plan.measurement for plan in verifies.values() if plan.shmoo is not None
        for point in plan.shmoo.points for step in point.steps
        if step.module == 'JUDGE' and step.module_plan is not None]
    helpers = {}
    for measurement in measurements:
        if measurement.resource != MeasurementResource.MLDPS or _family(measurement) != 'VOLTAGE':
            continue
        rails = tuple(name for name in facts.force_rails
            if name.casefold() != measurement.pin.casefold())
        if not rails:
            raise MeasurementResourceError(f'MEASUREMENT.POWER.RAIL_MISSING: {facts.cp}/{measurement.pin}')
        name = f'POWER_ON_MEASURE_{measurement.pin.upper()}'
        helpers[name] = MeasurementPowerOnPlan(name,rails,measurement.pin)
    return TargetMeasurementPlans(MappingProxyType(trims),MappingProxyType(verifies),tuple(helpers.values()))


def compile_measurement_targets(workbook, trim_specs, verify_plans):
    from program_gen.platform_program.facts import compile_pin_map_facts
    from program_gen.render_plan import TargetKey

    compiled = {}
    for _, row in workbook.dataframe('VERSION').iterrows():
        cp = str(row.get('CP num','')).strip().upper()
        if not any(plan.cp.casefold() == cp.casefold()
            for plan in (*trim_specs.values(),*verify_plans.values())):
            continue
        for variant in ('lab','production'):
            if variant == 'production' and str(row.get('tester','')).strip().casefold() != 'chroma':
                continue
            key = f'chroma:{cp.casefold()}:{variant}'
            try:
                pins = compile_pin_map_facts(workbook,TargetKey('chroma',cp,variant,'MEASUREMENT'))
                from types import SimpleNamespace
                facts = SimpleNamespace(platform='chroma',cp=cp,pins=pins.pins,
                    force_rails=tuple(pin.name for pin in pins.pins if pin.kind == 'pwr' and pin.name.upper() != 'VDDD'))
                compiled[key] = compile_measurement_target(trim_specs,verify_plans,facts)
            except (ValueError,KeyError,TypeError) as exc:
                # Availability stays target scoped, like pin-map generation.
                # The compiler records the error; adapters never re-parse pins.
                compiled[key] = TargetMeasurementPlans(MappingProxyType({}),MappingProxyType({}),error=str(exc))
    return MappingProxyType(compiled)
