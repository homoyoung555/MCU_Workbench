"""Chroma Adapters for shared ENTER and JUDGE plans."""

from program_gen.core.verify_modules import (
    EnterPlan,
    JudgeMeasurementKind,
    JudgePlan,
)
from program_gen.recipe_module_registry import RecipeModuleEmission
from program_gen.render_plan import ResourceRequirement
from program_gen.core.measurement_resource import MeasurementResource
from program_gen.platforms.chroma.measurement import mldps_force, mldps_judge
from program_gen.core.recipe_preparation import duration_text


def adapt_enter(plan: EnterPlan) -> RecipeModuleEmission:
    name = plan.pattern.name
    return RecipeModuleEmission(
        statements=(
            "  TEST_NUM++;",
            f'  TEST_NO(TEST_NUM); DATALOG_MSG="{name}";',
            f"  JUDGE_PAT({name},__{name});",
            *(("  WAIT("+duration_text(plan.wait)+");",) if plan.wait is not None else ()),
            "",
        ),
        resource_requires=(ResourceRequirement(
            plan.pattern.logical_identity,
            f"pat/{name}.pat",
            f"v13.pattern/1:chroma:{name}",
            "ENTER Pattern",
        ),),
    )


def adapt_judge(plan: JudgePlan) -> RecipeModuleEmission:
    fact = plan.measurement
    lines = []
    if plan.dac_final is not None:
        dac = plan.dac_final
        lines.extend((
            "  TEST_NUM++;",
            f'  TEST_NO(TEST_NUM); DATALOG_MSG="{plan.item.lower()}_trim";',
            "",
            "  SOCKET_INC(FRZ_OFF)",
            "  {",
            f'    JUDGE_VARIABLE(SOCKET,{dac.symbol}[SOCKET],0, '
            f'{dac.max_code}, "{dac.alias}");',
            "  }",
            "",
        ))
    if fact.kind is JudgeMeasurementKind.FREQUENCY:
        if plan.dac_final is None:
            lines.append(f"  SET_TFTM_MODE({fact.pin}, SCHMITT_ON);")
        lines.append(f'  DATALOG_MSG="{fact.alias}";')
        lines.append(
            f"  JUDGE_FREQ({fact.pin}, , , ,{_num(fact.low_limit)}{fact.unit}, "
            f"{_num(fact.high_limit)}{fact.unit}, {fact.gate}, , {fact.settle}, );"
        )
    elif fact.resource == MeasurementResource.MLDPS:
        lines.append(mldps_force(fact.kind.value, fact.pin, fact.force,settings=fact.mldps_settings))
        lines.append(f'  DATALOG_MSG="{fact.alias}";')
        lines.append(mldps_judge(fact.kind.value, fact.pin,
            fact.low_limit, fact.high_limit, fact.unit, fact.settle,
            sample_count=fact.sample_count))
    else:
        operation = "V" if fact.kind is JudgeMeasurementKind.VOLTAGE else "I"
        if fact.ppmu_settings is not None:
            if fact.ppmu_settings.error:
                raise ValueError(fact.ppmu_settings.error)
            clamp = fact.ppmu_settings.final_current_range
            if fact.kind is JudgeMeasurementKind.VOLTAGE:
                lines.append(f"  FORCE_I_PPMU({fact.pin}, {fact.force}, {clamp}, ,6V, -2V ,3mS);")
            else:
                lines.append(f"  FORCE_V_PPMU({fact.pin}, {fact.force}, ,{clamp}, , 2mS);")
        elif fact.kind is JudgeMeasurementKind.VOLTAGE:
            from program_gen.platforms.chroma.standard_trim_renderer import _ppmu_i_clamp, _parse_force_current
            magnitude, unit = _parse_force_current(fact.force)
            clamp = _ppmu_i_clamp(magnitude, unit)
            lines.append(
                f"  FORCE_I_PPMU({fact.pin}, {fact.force}, {clamp}, ,6V, -2V ,3mS);"
            )
        else:
            from program_gen.platforms.chroma.standard_trim_renderer import _ppmu_i_clamp
            clamp = _ppmu_i_clamp(fact.low_limit, fact.unit, fact.high_limit)
            lines.append(
                f"  FORCE_V_PPMU({fact.pin}, {fact.force}, ,{clamp}, , 2mS);"
            )
        lines.append(f'  DATALOG_MSG="{fact.alias}";')
        lines.append(
            f"  JUDGE_{operation}_PPMU({fact.pin}, {_num(fact.low_limit)}{fact.unit}, "
            f"{_num(fact.high_limit)}{fact.unit}, 2mS,{fact.sample_count},AVE,{fact.settle},,);"
        )
    return RecipeModuleEmission(statements=tuple(lines))


def _num(value: float) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


__all__ = ["adapt_enter", "adapt_judge"]
