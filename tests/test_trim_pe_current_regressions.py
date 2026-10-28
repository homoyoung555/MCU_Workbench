"""PE column and PPMU search ranges must survive the native Trim path."""
from dataclasses import replace
from unittest.mock import patch
import pytest
from program_gen.core.trim_spec import compile_trim_specs
from program_gen.render_plan import TargetKey
from program_gen.standard_trim.function_blocks import render_standard_trim
from tests.test_trim_spec import _flow_row, _pattern_rows, _nm_pattern_rows
from tests.test_standard_trim_contribution import _schedule


def compile_spec(*, pe="/", unit="V", target=1.4, force="0uA"):
    flow=_flow_row(item="Vpose", bits=4, pe=pe, unit=unit, force=force)
    flow.loc[0,"target"]=target
    flow.loc[0,"low_range(%)"]="2%"
    flow.loc[0,"high_range(%)"]="2%"
    return compile_trim_specs(flow,_pattern_rows("Vpose","3,DAC[3:0]=0000*"),
        nm_pattern_frame=_nm_pattern_rows())[0]


def blocks(spec, platform="chroma"):
    return [f.content.decode("utf-8") for f in render_standard_trim(spec,
        TargetKey(platform,"CP1","production","V_TEST_CP1"),_schedule(spec))]


@pytest.mark.parametrize("pe",["erase","program"])
@pytest.mark.parametrize("platform",["chroma","s100"])
def test_pe_column_wraps_every_search_and_final_measurement(pe,platform):
    spec=compile_spec(pe=pe)
    name=spec.search.per_point_actions[1].reference
    for body in blocks(spec,platform):
        before=f"JUDGE_PAT({name},{name}:pe_1);" if platform=="chroma" else f"RUN_PATTERN({name}:START,{name}:pe_1,1,TS_5MHZ);"
        after=f"JUDGE_PAT({name}:pe_1,__{name});" if platform=="chroma" else f"RUN_PATTERN({name}:pe_1,{name}:END,1,TS_5MHZ);"
        assert body.count(before)==body.count(after)==2
        search=body[body.index("\n  do\n") if platform=="chroma" else body.index("\n\tdo\n"):body.index("}while")]
        assert search.index(before)<search.index("MEAS_")<search.index(after)
        tail=body[body.index("}while"):]
        judge="JUDGE_V_PPMU" if platform=="chroma" else "LOGIC_PPMU_MV"
        assert tail.index(before)<tail.index(judge)<tail.index(after)


@pytest.mark.parametrize("pe",["/","no",""])
def test_no_pe_does_not_invent_pattern_runs(pe):
    for body in blocks(compile_spec(pe=pe)):
        assert ":pe_1" not in body


@pytest.mark.parametrize("unit,target,search,final",[
    ("uA",10,"@200uA","@20uA"),
    ("uA",-10,"@200uA","@20uA"),
    ("mA",.1,"@2mA","@200uA"),
    ("nA",10000,"@200uA","@20uA"),
])
def test_current_search_and_final_ranges_come_from_upper_plan(unit,target,search,final):
    spec=compile_spec(unit=unit,target=target,force="0V")
    with patch("program_gen.workbook.WorkbookReader.read",side_effect=AssertionError("renderer reread workbook")), patch("program_gen.platforms.chroma.standard_trim_renderer._ppmu_i_clamp",side_effect=AssertionError("renderer recompiled current range")), patch("program_gen.core.measurement_resource.compile_trim_ppmu_force",side_effect=AssertionError("renderer recompiled typed force")):
        for body in blocks(spec):
            assert f"FORCE_V_PPMU(TP, 0V, ,{search}," in body[:body.index("\n  do\n")]
            assert f"FORCE_V_PPMU(TP, 0V, ,{final}," in body[body.index("}while"):]


@pytest.mark.parametrize("target,expected",[(1.9/6,"@2uA"),(2/6,"@20uA"),(20/6,"@200uA"),(200/6,"@2mA"),(2000/6,"@32mA")])
def test_search_range_boundaries_are_compiled_once(target,expected):
    spec=compile_spec(unit="uA",target=target,force="0V")
    assert spec.measurement.ppmu_settings.search_current_range==expected


def test_out_of_range_is_rejected_before_the_ppmu_target_is_rendered():
    from types import SimpleNamespace as NS
    from program_gen.core.measurement_resource import bind_trim_measurement
    from program_gen.platform_program.facts import PinBinding
    spec=compile_spec(unit="mA",target=10,force="0V")
    assert spec.measurement.ppmu_settings.error
    facts=NS(platform="chroma",cp="CP1",pins=(PinBinding("TP","io",2,("1",)),))
    with pytest.raises(ValueError,match="32mA"):
        bind_trim_measurement(spec,facts)


def test_upper_compiler_carries_an_explicit_pe_window_and_measurement_units():
    for unit,target,scale in [("nA",10000,1e9),("uA",10,1e6),("mA",.1,1e3),("A",.0001,1)]:
        spec=compile_spec(pe="erase",unit=unit,target=target,force="0V")
        assert spec.pe_window.before.span.start_label=="START"
        assert spec.pe_window.before.span.end_label=="pe_1"
        assert spec.pe_window.after.span.end_label=="END"
        assert spec.measurement.ppmu_settings.result_multiplier==scale
        for body in blocks(spec):
            assert f"RESULT_PIN(SOCKET, TP)*{int(scale)}; //{unit}" in body


@pytest.mark.parametrize("platform",["chroma","s100"])
def test_pe_also_wraps_dac_adjust_remeasurement(platform):
    from program_gen.core.trim_spec import TrimOperation,DacAdjustment
    spec=compile_spec(pe="program")
    spec=replace(spec,operations=(*spec.operations[:-1],TrimOperation("DAC_ADJ"),spec.operations[-1]),
        adjust=DacAdjustment("<",1.16,1))
    name=spec.pe_window.before.pattern.name
    for body in blocks(spec,platform):
        start=f"JUDGE_PAT({name},{name}:pe_1);" if platform=="chroma" else f"RUN_PATTERN({name}:START,{name}:pe_1,1,TS_5MHZ);"
        end=f"JUDGE_PAT({name}:pe_1,__{name});" if platform=="chroma" else f"RUN_PATTERN({name}:pe_1,{name}:END,1,TS_5MHZ);"
        assert body.count(start)==body.count(end)==3


@pytest.mark.parametrize("platform",["chroma","s100"])
def test_pe_also_wraps_frequency_search(platform):
    spec=compile_spec(pe="erase",unit="KHz",target=100,force="/")
    name=spec.pe_window.before.pattern.name
    for body in blocks(spec,platform):
        assert body.count(f"{name}:pe_1")==4



def test_lower_renderers_reject_missing_compiled_facts_instead_of_guessing():
    spec=compile_spec(pe="erase")
    with pytest.raises(ValueError,match="SC.PE.PLAN_MISSING"):
        blocks(replace(spec,pe_window=None))
    spec=compile_spec(unit="uA",target=10,force="0V")
    with pytest.raises(ValueError,match="PPMU.FORCE.PLAN_MISSING"):
        blocks(replace(spec,measurement=replace(spec.measurement,ppmu_settings=None)))
