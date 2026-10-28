"""Standalone dynamic pumps restore captured OTP values before SETVPOSP."""

from __future__ import annotations

import pandas as pd
import pytest

from program_gen.core.addr_map import compile_addr_map_catalog
from program_gen.core.fbist_pattern_plan import (
    FbistPatternField, FbistPatternGenerationPlan, FbistPumpAggregate, FbistPumpTarget,
)
from program_gen.core.flash_label_plan import compile_flash_label_contract
from program_gen.core.logical_item import logical_item_key
from program_gen.core.memory_wakeup import DacValueSourceKind
from program_gen.core.persistence_recipe import PersistenceOperation, PersistencePlan
from program_gen.core.project_mappings import StorageMapping, StorageTarget
from program_gen.core.trim_data import TrimDataBinding, TrimDataPlan
from program_gen.core.trimdata_read import TrimdataReadCompileError, compile_trimdata_read_plan
from program_gen.platforms.chroma.trimdata_read_adapter import adapt_read_otp_map as chroma_read
from program_gen.platforms.s100.trimdata_read_adapter import adapt_read_otp_map as s100_read


def _row(register="TRIM0", expression="8'b0,TRM_PUMP[3:0],4'b0", *, page="trim0", cp="CP1,CP2"):
    return {
        "Word No.": page, "line": cp, "SM Address": "RA=0x1;",
        "bit[31:16]": "反码", "bit[15:0]": f"{register}[15:0]",
        "data type": "lable", "CP Data[31:0]": "32'hFF5F_00A0",
        "CP addr map": expression,
    }


def _fbist(*items):
    targets = tuple(
        FbistPumpTarget(
            item, index + 2, "set_all_final_vposp", "pump dac", f"{index + 1:07b}",
            FbistPatternField(index + 2, 0, f"BIAS{index}", f"bias{index}",
                              0, width, width - 1, 0, "x" * width, True),
        )
        for index, (item, width) in enumerate(items or (("Pump", 4),))
    )
    return FbistPatternGenerationPlan(
        "standalone-readback", "PA0", "PA1", (), (),
        FbistPumpAggregate("set_all_final_vposp", (), targets),
        tuple(dict.fromkeys(logical_item_key(target.item) for target in targets)), (),
    )


def _compile(rows=None, *, mappings=(), fbist=None, trim_bindings=(), pages=("trim0",)):
    catalog = compile_addr_map_catalog(pd.DataFrame(rows or [_row()]), trim_storage_mappings=mappings)
    persistence = PersistencePlan("CP2", tuple(
        PersistenceOperation(module, 3, pages, pages)
        for module in ("READOTPMAP", "LOADMAP", "SETVPOSP", "CHECKOTP")
    ))
    return compile_trimdata_read_plan(
        persistence, TrimDataPlan(tuple(trim_bindings), {}), catalog,
        excel_row=3, power_profile="VCC_TYP", fbist_plan=fbist or _fbist(),
        flash_labels=compile_flash_label_contract(catalog), read_bit=64,
    )


def test_standalone_pump_restores_each_site_and_prepares_its_dynamic_label():
    plan = _compile()
    read = plan.steps[0].module_plan

    assert len(read.pumps) == 1
    pump = read.pumps[0]
    assert logical_item_key(pump.item) == "pump"
    assert pump.field.register == "TRIM0"
    assert tuple(source.kind for source in pump.sources) == (
        DacValueSourceKind.CURRENT_DAC_FINAL, DacValueSourceKind.RESTORED_REG,
    )
    assert pump.sources[0].symbol == "PUMP_DAC_FINAL"
    assert (pump.restored_sources[0].register, pump.restored_sources[0].lsb,
            pump.restored_sources[0].width) == ("TRIM0", 4, 4)
    assert pump.select_source(current_dac_final_available=True, restored_reg_available=True) == pump.sources[0]
    assert pump.select_source(current_dac_final_available=False, restored_reg_available=True) == pump.sources[1]
    assert [update.pump.symbol for update in plan.steps[2].module_plan.updates] == ["PUMP_DAC_FINAL"]
    assert "PUMP_DAC_FINAL[SOCKET]=(REG_TRIM0[SOCKET]>>4)&0xF;" in "\n".join(chroma_read(read).statements)
    assert "PUMP_DAC_FINAL[T_SOCKET]=(REG_TRIM0[T_SOCKET]>>4)&0xF;" in "\n".join(s100_read(read).statements)


def test_explicit_storage_mapping_overrides_legacy_names_without_a_trim_binding():
    physical = _row(expression="Ignored_Trim[3:0]")
    physical["description"] = "8'b0,PHYSICAL_BIAS[3:0],4'b0"
    plan = _compile(
        [physical, _row("LEGACY", "Pump_Trim[3:0]")],
        mappings=(StorageMapping("PUMP", (StorageTarget("trim0", "TRIM0", "PHYSICAL_BIAS"),)),),
    )

    pump = plan.steps[0].module_plan.pumps[0]
    assert (pump.field.name, pump.field.register, pump.field.lsb) == ("PHYSICAL_BIAS", "TRIM0", 4)


@pytest.mark.parametrize("rows,mappings", [
    ([_row(expression="Other_Trim[3:0]")], ()),
    ([_row(cp="CP1")], ()),
    ([_row()], (StorageMapping("Pump", ()),)),
])
def test_missing_applicable_standalone_storage_is_rejected(rows, mappings):
    with pytest.raises(TrimdataReadCompileError) as raised:
        _compile(rows, mappings=mappings)
    assert raised.value.code == "TRIMDATA_READ.PUMP.REG_MISSING"


@pytest.mark.parametrize("explicit", [False, True])
def test_ambiguous_standalone_storage_is_rejected(explicit):
    mappings = (StorageMapping("Pump", (
        StorageTarget("trim0", "TRIM0", "TRM_PUMP"),
        StorageTarget("trim0", "TRIM1", "TRM_PUMP"),
    )),) if explicit else ()
    with pytest.raises(TrimdataReadCompileError) as raised:
        _compile([_row(), _row("TRIM1")], mappings=mappings)
    assert raised.value.code == "TRIMDATA_READ.PUMP.REG_AMBIGUOUS"


@pytest.mark.parametrize("storage_width", [3, 5])
def test_standalone_storage_width_must_match_dynamic_field(storage_width):
    with pytest.raises(TrimdataReadCompileError) as raised:
        _compile([_row(expression=f"Pump_Trim[{storage_width - 1}:0]")])
    assert raised.value.code == "TRIMDATA_READ.PUMP.WIDTH_MISMATCH"


def test_all_standalone_dynamic_fields_must_have_compatible_widths():
    with pytest.raises(TrimdataReadCompileError) as raised:
        _compile(fbist=_fbist(("Pump", 4), ("Pump", 3)))
    assert raised.value.code == "TRIMDATA_READ.PUMP.WIDTH_MISMATCH"


def test_standalone_storage_must_be_in_the_captured_page_set():
    with pytest.raises(TrimdataReadCompileError) as raised:
        _compile([_row(expression="Other_Trim[3:0]"), _row("TRIM1", page="trim1")])
    assert raised.value.code == "TRIMDATA_READ.PUMP.CAPTURE_MISSING"


def test_existing_trim_pumps_keep_duplicate_fallbacks_and_are_not_added_twice():
    trim = TrimDataBinding("Pump", "CP1", 4, True)
    plan = _compile([_row(), _row("TRIM1")], trim_bindings=(trim,))

    pumps = plan.steps[0].module_plan.pumps
    assert len(pumps) == 1
    assert pumps[0].sources[0].symbol == trim.dac_final_symbol
    assert [source.register for source in pumps[0].restored_sources] == ["TRIM0", "TRIM1"]


def test_standalone_pump_is_added_after_existing_trim_pumps():
    trim = TrimDataBinding("TrimPump", "CP1", 4, True)
    plan = _compile(
        [_row(expression="TrimPump_Trim[3:0],Pump_Trim[3:0]")],
        trim_bindings=(trim,), fbist=_fbist(("TrimPump", 4), ("Pump", 4)),
    )

    assert [logical_item_key(pump.item) for pump in plan.steps[0].module_plan.pumps] == ["trimpump", "pump"]
    assert [update.pump.symbol for update in plan.steps[2].module_plan.updates] == [
        "TRIMPUMP_DAC_FINAL", "PUMP_DAC_FINAL",
    ]
