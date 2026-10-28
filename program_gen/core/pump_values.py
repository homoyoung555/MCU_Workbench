"""Resolve non-Trim Pump presets from product storage facts before rendering."""
from program_gen.core.fbist_pattern_plan import compile_fbist_label_catalog
from program_gen.core.logical_item import logical_dac_final_symbol, logical_item_key
from program_gen.core.set_vposp import PumpDacPlan, SetVpospCompileError


def compile_pump_value_plans(fbist_plan, flow, addr_map, *, cp, row, recipe_rows):
    trim_items = {
        logical_item_key(record.get('item', '')) for _, record in flow.iterrows()
        if str(record.get('type', '')).strip().casefold() == 'trim'
    }
    restored = any(
        position < row
        and str(flow.iloc[position].get('CP NO', '')).strip().casefold() == cp.casefold()
        and any(call.name == 'READOTPMAP' for call in getattr(recipe, 'operations', ()))
        for position, recipe in recipe_rows.items()
    )
    labels = compile_fbist_label_catalog(fbist_plan)
    result = []
    for item in fbist_plan.pump_items:
        key = logical_item_key(item)
        initial = None
        if key not in trim_items:
            candidates = addr_map.selected_storage_fields('trim', item)
            layouts = tuple(field for field in (addr_map.fields if candidates is None else candidates)
                if field.register_layout.applies_to(cp) and addr_map.matches_trim(cp, item, field))
            if len(layouts) != 1:
                raise SetVpospCompileError('SETVPOSP.PUMP.SOURCE_AMBIGUOUS',
                    f'{cp} standalone Pump {item} requires one ADDR_MAP field; found {len(layouts)}')
            layout = layouts[0]
            item_labels = tuple(label for label in labels if logical_item_key(label.item) == key)
            if not item_labels or any(label.bit_width != layout.width for label in item_labels):
                raise SetVpospCompileError('SETVPOSP.PUMP.WIDTH_MISMATCH',
                    f'{cp} standalone Pump {item} storage and Pattern widths differ')
            if not restored:
                # xxxx 是 Pattern 占位，初始 DAC 由 ADDR_MAP 的完整 CP 默认值提供。
                initial = (layout.register_layout.default_real_value >> layout.lsb) & ((1 << layout.width)-1)
        result.append(PumpDacPlan(item, logical_dac_final_symbol(item), initial))
    return tuple(result)
