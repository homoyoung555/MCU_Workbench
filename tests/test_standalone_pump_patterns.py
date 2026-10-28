"""Explicit pump DAC definitions participate independently of FLOW selection."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from program_gen.core.fbist_pattern_plan import (
    FbistPatternCompileError,
    compile_fbist_label_catalog,
    compile_fbist_pattern_plan,
    compile_ordinary_fbist_pattern_plan,
    compile_pump_fbist_pattern_plan,
)
from program_gen.workbook import TableModel
from tests.test_fbist_pattern_plan import make_workbook


def workbook(rows, flow=None):
    return make_workbook(
        pattern_rows=rows,
        flow_rows=flow if flow is not None else [{"item": "Other", "PUMP": "no"}],
        version_rows=[{"CLK PIN": "PA11", "SWD PIN": "PA13"}],
    )


def compile_full(model):
    return compile_fbist_pattern_plan(model, model.dataframe("FLOW"))


@pytest.mark.parametrize("compile_plan", [compile_full, compile_pump_fbist_pattern_plan])
def test_standalone_pump_fields_join_selected_trim_fields(compile_plan):
    model = workbook([
        {"item": "Standalone Pump", "pattern": "pump dac", "addr": "0000001",
         "description": "7,BIAS[3:0]=1010*\n15,STATIC[3:0]=1111"},
        {"addr": "0000010", "description": "1,TRIGGER=1"},
        {"item": "Trim", "pattern": "trim dac", "addr": "0000001",
         "description": "3,TRIM_DAC[3:0]=001x"},
        {"item": "Other", "pattern": "trim dac", "addr": "0000010",
         "description": "3,OTHER_DAC[3:0]=0000*"},
    ], [{"item": "TRIM", "PUMP": "yes"}])

    plan = compile_plan(model)

    assert plan.pump_items == ("trim", "standalone pump")
    assert plan.pump_aggregate.pattern_name == "set_all_final_vposp"
    assert [target.item for target in plan.pump_aggregate.targets] == ["Standalone Pump", "Trim"]
    assert [target.field.label_base for target in plan.pump_aggregate.targets] == ["bias", "trim_dac"]
    assert len(plan.pump_aggregate.writes) == 1
    assert plan.pump_aggregate.writes[0].data_bits == "0000000010100010"
    assert [entry.field_label_base for entry in compile_fbist_label_catalog(plan)] == ["bias", "trim_dac"]


@pytest.mark.parametrize("compile_plan", [compile_full, compile_pump_fbist_pattern_plan])
def test_standalone_pump_needs_no_selected_flow_item_and_preserves_inheritance(compile_plan):
    plan = compile_plan(workbook([
        {"item": "Pump", "pattern": "pump dac", "addr": "0000001",
         "description": "7,BIAS[3:0]=1010*"},
        {"addr": "0000001", "description": "3,DAC[3:0]=001x"},
        {"item": "PUMP", "pattern": "pump dac", "addr": "0000010",
         "description": "3,OTHER[3:0]=0000*"},
    ]))

    assert plan.pump_items == ("pump",)
    assert not plan.patterns
    assert [target.excel_row for target in plan.pump_aggregate.targets] == [2, 3, 4]
    assert [write.addr_bits for write in plan.pump_aggregate.writes] == ["0000001", "0000010"]


@pytest.mark.parametrize("compile_plan", [compile_full, compile_pump_fbist_pattern_plan])
def test_standalone_pump_does_not_select_same_item_trim_dac(compile_plan):
    plan = compile_plan(workbook([
        {"item": "Pump", "pattern": "trim dac", "addr": "0000010",
         "description": "3,TRIM_ONLY[3:0]=1111*"},
        {"pattern": "pump dac", "addr": "0000001", "description": "3,DAC[3:0]=0000*"},
    ]))

    assert plan.pump_items == ("pump",)
    assert [target.field.label_base for target in plan.pump_aggregate.targets] == ["dac"]
    assert [write.addr_bits for write in plan.pump_aggregate.writes] == ["0000001"]


def test_pump_only_accepts_empty_flow_table_with_required_schema():
    model = workbook([
        {"item": "Pump", "pattern": "pump dac", "addr": "0000001",
         "description": "3,DAC[3:0]=0000*"},
    ])
    model = replace(model, tables=tuple(
        TableModel.from_dataframe("FLOW", pd.DataFrame(columns=["item", "PUMP"]))
        if table.title == "FLOW" else table for table in model.tables
    ))

    assert compile_pump_fbist_pattern_plan(model).pump_items == ("pump",)


@pytest.mark.parametrize("compile_plan", [compile_full, compile_pump_fbist_pattern_plan])
def test_standalone_pump_without_any_dynamic_field_is_rejected(compile_plan):
    with pytest.raises(FbistPatternCompileError, match="动态"):
        compile_plan(workbook([
            {"item": "Pump", "pattern": "pump dac", "addr": "0000001",
             "description": "3,DAC[3:0]=0000"},
        ]))


@pytest.mark.parametrize("compile_plan", [compile_full, compile_pump_fbist_pattern_plan])
@pytest.mark.parametrize("second_addr,second_field,diagnostic", [
    ("0000010", "DAC", "label base 重复"),
    ("0000001", "OTHER", "位段重叠"),
])
def test_standalone_pump_fields_keep_aggregate_conflict_checks(
    compile_plan, second_addr, second_field, diagnostic,
):
    with pytest.raises(FbistPatternCompileError, match=diagnostic):
        compile_plan(workbook([
            {"item": "First", "pattern": "pump dac", "addr": "0000001",
             "description": "3,DAC[3:0]=0000*"},
            {"item": "Second", "pattern": "pump dac", "addr": second_addr,
             "description": f"3,{second_field}[3:0]=0000*"},
        ]))


def test_standalone_pump_does_not_hide_selected_flow_item_without_dynamic_fields():
    model = workbook([
        {"item": "Pump", "pattern": "pump dac", "addr": "0000001",
         "description": "3,DAC[3:0]=0000*"},
        {"item": "Missing", "pattern": "trim dac", "addr": "0000010",
         "description": "3,STATIC[3:0]=0000"},
    ], [{"item": "Missing", "PUMP": "yes"}])

    with pytest.raises(FbistPatternCompileError, match="missing"):
        compile_pump_fbist_pattern_plan(model)


def test_standalone_pump_does_not_hide_malformed_selected_flow_row():
    model = workbook([
        {"item": "Pump", "pattern": "pump dac", "addr": "0000001",
         "description": "3,DAC[3:0]=0000*"},
    ], [{"item": "", "PUMP": "yes"}])

    with pytest.raises(FbistPatternCompileError, match="FLOW row 2"):
        compile_pump_fbist_pattern_plan(model)


def test_ordinary_scope_keeps_ignoring_standalone_pump_definitions():
    model = workbook([
        {"item": "Ordinary", "pattern": "trim dac", "addr": "0000001",
         "description": "3,DAC[3:0]=0000*"},
        {"item": "Pump", "pattern": "pump dac", "addr": "bad", "description": "unfinished"},
    ])

    plan = compile_ordinary_fbist_pattern_plan(model)

    assert [pattern.pattern_name for pattern in plan.patterns] == ["set_ordinary_dac"]
    assert plan.pump_items == ()
    assert not plan.pump_aggregate.targets
