from dataclasses import replace
from types import SimpleNamespace

import pandas as pd
import pytest

from program_gen.core.addr_map import compile_addr_map_catalog
from program_gen.core.fbist_pattern_plan import FbistPatternField, FbistPatternGenerationPlan, FbistPumpAggregate, FbistPumpTarget
from program_gen.core.flash_window import compile_flash_window_plans
from program_gen.core.set_vposp import SetVpospSnapshot, compile_set_vposp_plan
from program_gen.core.declaration_plan import compile_declaration_plan
from program_gen.program_plan import RuntimeSymbol, SymbolRef
from program_gen.platforms.chroma.set_vposp_adapter import adapt_set_vposp as chroma
from program_gen.platforms.s100.set_vposp_adapter import adapt_set_vposp as s100
from tests.test_flash_window import _operation, _recipe, _flash_requests


def catalog(expression="8'h0,Vcsl_Trim[3:0],Vneg2_Trim[3:0]"):
    return compile_addr_map_catalog(pd.DataFrame([{
        'Word No.':'trim0','line':'CP1/2/3','SM Address':'RA=0x1;',
        'bit[31:16]':'反码','bit[15:0]':'FLASH_OP2[15:0]',
        'data type':'lable','CP Data[31:0]':"32'hFF45_00BA",'CP addr map':expression,
    }]))


def fbist():
    targets = tuple(FbistPumpTarget(item, row, '', 'pump dac', '0010010',
        FbistPatternField(row,0,item,item.lower(),high,4,high,high-3,'xxxx',True))
        for row,item,high in [(2,'Vneg2',3),(3,'Vcsl',7)])
    return FbistPatternGenerationPlan('wb','PA0','PA1',(),(),FbistPumpAggregate('set_all_final_vposp',(),targets),('vneg2','vcsl'),())


def compile_window(*, restored=False, address_map=None, pattern_plan=None):
    flow = pd.DataFrame([{'CP NO':'CP1','item':'Prior','type':'read'},
        {'CP NO':'CP1','item':'Memory_Wakeup','type':'wake','Vcc':'VCC_TYP'}])
    recipes = {1:_recipe('BUILDMAP','SETVPOSP','NMLOOP')}
    if restored:
        recipes[0] = _recipe('READOTPMAP')
    plans = compile_flash_window_plans((_operation(1,'CP1','FLASH_WINDOW'),), recipes,
        flow, {}, address_map or catalog(), pattern_plan or fbist(), _flash_requests())
    return plans.plans[1], flow


def test_first_prepare_uses_product_defaults_for_every_site_and_both_platforms():
    plan, _ = compile_window()
    step = next(s.module_plan for s in plan.steps if s.module=='SETVPOSP')
    for adapter in (chroma,s100):
        text = '\n'.join(adapter(step).statements)
        site = 'SOCKET' if adapter is chroma else 'T_SOCKET'
        assert f'VNEG2_DAC_FINAL[{site}]=10;' in text
        assert f'VCSL_DAC_FINAL[{site}]=11;' in text


def test_defaults_do_not_overwrite_readback_or_later_runtime_changes():
    restored, _ = compile_window(restored=True)
    restored_step = next(s.module_plan for s in restored.steps if s.module=='SETVPOSP')
    assert 'VNEG2_DAC_FINAL[SOCKET]=10;' not in '\n'.join(chroma(restored_step).statements)
    first, _ = compile_window()
    step = next(s.module_plan for s in first.steps if s.module=='SETVPOSP')
    pumps = tuple(update.pump for update in step.updates)
    labels = tuple(update.label for update in step.updates)
    later = compile_set_vposp_plan(pumps,labels,
        SetVpospSnapshot(frozenset(('vneg2','vcsl'))).invalidate(('vneg2',)),
        swd_pin=step.swd_pin,run_pattern=step.run_pattern)
    assert 'VNEG2_DAC_FINAL[SOCKET]=10;' not in '\n'.join(chroma(later.plan).statements)


@pytest.mark.parametrize('expression',["12'h0,Other[3:0]","8'h0,Vneg2_Trim[3:0],Vneg2_Trim[3:0]","9'h0,Vneg2_Trim[2:0],Vcsl_Trim[3:0]"])
def test_standalone_defaults_require_complete_unambiguous_matching_storage(expression):
    with pytest.raises(ValueError):
        compile_window(address_map=catalog(expression))


def test_flash_window_closes_standalone_runtime_declarations():
    window, _ = compile_window()
    cp = SimpleNamespace(cp='CP1',runtime_state=SimpleNamespace(symbols=(),
        flash_window_plans={1:window}, persistence_rows={},memory_wakeup_plan=None))
    declarations = compile_declaration_plan(cp,SimpleNamespace(addr_map=catalog()))
    assert declarations.require('VNEG2_DAC_FINAL').bit_width==4
    assert declarations.require('VCSL_DAC_FINAL').bit_width==4


def test_unused_pump_defaults_do_not_require_storage_in_an_unrelated_cp():
    flow=pd.DataFrame([{'CP NO':'CP4','item':'Other','type':'verify'}])
    plans=compile_flash_window_plans((_operation(0,'CP4','STANDARD_VERIFY'),),
        {0:_recipe('ENTER','JUDGE')},flow,{},catalog(),fbist(),_flash_requests())
    assert not plans.plans


def test_pattern_item_alias_uses_same_runtime_value_and_dirty_identity():
    pattern = fbist()
    first, second = pattern.pump_aggregate.targets
    pattern = replace(pattern, pump_aggregate=replace(pattern.pump_aggregate,
        targets=(replace(first, item='Vneg2_Trim'), second)))
    window, _ = compile_window(pattern_plan=pattern)
    step = next(s.module_plan for s in window.steps if s.module == 'SETVPOSP')
    assert 'VNEG2_DAC_FINAL[SOCKET]=10;' in '\n'.join(chroma(step).statements)
    refreshed = compile_set_vposp_plan(tuple(u.pump for u in step.updates),
        tuple(u.label for u in step.updates),
        SetVpospSnapshot(frozenset(('vneg2', 'vcsl'))).invalidate(('Vneg2_Trim',)),
        swd_pin=step.swd_pin, run_pattern=step.run_pattern)
    assert [u.pump.symbol for u in refreshed.plan.updates] == ['VNEG2_DAC_FINAL']
    assert refreshed.plan.updates[0].pump.initial_value is None


def test_single_target_adjust_leaves_other_pump_unprepared_until_first_wakeup():
    flow = pd.DataFrame([
        {'CP NO':'CP1', 'item':'Vneg2', 'type':'trim'},
        {'CP NO':'CP1', 'item':'Adjust', 'type':'adjust'},
        {'CP NO':'CP1', 'item':'Memory_Wakeup', 'type':'wake', 'Vcc':'VCC_TYP'},
    ])
    adjust = SimpleNamespace(steps=(
        SimpleNamespace(module='DAC_ADJ', module_plan=SimpleNamespace(target_symbol='VNEG2_DAC_FINAL')),
        SimpleNamespace(module='SETVPOSP', module_plan=SimpleNamespace(
            updates=(SimpleNamespace(pump=SimpleNamespace(item='Vneg2')),))),
    ))
    operations = (replace(_operation(0,'CP1','STANDARD_TRIM'), item='Vneg2', source_type='trim'),
        _operation(1,'CP1','DAC_ADJUST'), _operation(2,'CP1','FLASH_WINDOW'))
    plans = compile_flash_window_plans(operations,
        {1:_recipe('DAC_ADJ','SETVPOSP','COMMIT'), 2:_recipe('SETVPOSP','NMLOOP')},
        flow, {}, catalog(), fbist(), _flash_requests(), dac_adjust_plans={1:adjust})
    wakeup = next(s.module_plan for s in plans.plans[2].steps if s.module == 'SETVPOSP')
    assert [u.pump.symbol for u in wakeup.updates] == ['VCSL_DAC_FINAL']
    assert 'VCSL_DAC_FINAL[SOCKET]=11;' in '\n'.join(chroma(wakeup).statements)


def test_pump_consumer_rejects_incompatible_existing_runtime_declaration():
    window, _ = compile_window()
    runtime = RuntimeSymbol(SymbolRef('CP1','RESULT','VNEG2_DAC_FINAL'),
        producer_order=0, value_type='DOUBLE')
    cp = SimpleNamespace(cp='CP1',runtime_state=SimpleNamespace(symbols=(runtime,),
        flash_window_plans={1:window},persistence_rows={},memory_wakeup_plan=None))
    with pytest.raises(ValueError, match='DP.DECLARATION.CONFLICT'):
        compile_declaration_plan(cp,SimpleNamespace(addr_map=catalog()))
