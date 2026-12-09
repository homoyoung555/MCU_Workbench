import pytest
from program_gen.core.default_initialization import merge_default_initializations as merge


def test_independent_bitfields_and_already_refreshed_literal():
    before='REG_FLASH_OP1[SOCKET]=(0<<12)+(0<<2);'
    generated='REG_FLASH_OP1[SOCKET]=(0<<12)+(1<<2);'
    custom='// retain formatting\nREG_FLASH_OP1[SOCKET] = (2 << 12) + (1 << 2);'
    assert merge(before,generated,custom,{'REG_FLASH_OP1'}) == custom


def test_updates_only_generated_changed_numeric_token():
    before='REG_FLASH_OP1[SOCKET]=(0<<12)+(0<<2);'
    generated='REG_FLASH_OP1[SOCKET]=(0<<12)+(1<<2);'
    custom='REG_FLASH_OP1[SOCKET] = (2 << 12) + (0 /* old */ << 2); other();'
    assert merge(before,generated,custom,{'REG_FLASH_OP1'},propagate_symbols={'REG_FLASH_OP1'}) == custom.replace('0 /* old */','1 /* old */')


def test_scalar_default_refresh():
    assert merge('FIELD_DAC_FINAL=0;','FIELD_DAC_FINAL=14;','FIELD_DAC_FINAL = 0;',{'FIELD_DAC_FINAL'}) == 'FIELD_DAC_FINAL = 0;'


def test_runtime_default_propagation_requires_explicit_symbol_selection():
    assert merge('FIELD=0;','FIELD=14;','FIELD=0;',{'FIELD'},propagate_symbols={'FIELD'})=='FIELD=14;'


def test_scalar_conflict():
    with pytest.raises(ValueError,match='conflicting'):
        merge('VCSL_DAC_FINAL=0;','VCSL_DAC_FINAL=14;','VCSL_DAC_FINAL=7;',{'VCSL_DAC_FINAL'})


@pytest.mark.parametrize('custom', ['REG=OTHER+0;', 'REG=FLAG-0;', 'REG=FLAG+0+1;', 'REG=FLAG+0;REG=FLAG+0;', 'OTHER=FLAG+0;'])
def test_reject_graph_or_occurrence_changes(custom):
    with pytest.raises(ValueError):
        merge('REG=FLAG+0;','REG=FLAG+1;',custom,{'REG'})


def test_reject_shift_count_change():
    with pytest.raises(ValueError,match='shift count'):
        merge('REG=(0<<2);','REG=(1<<2);','REG=(0<<3);',{'REG'})


def test_numeric_spelling_equivalence_and_untouched_nonallowed():
    assert merge('REG=0x00U;','REG=0x0EU;','REG=0; OTHER=7;',{'REG'},propagate_symbols={'REG'}) == 'REG=0x0EU; OTHER=7;'


def test_reject_parenthesized_shift_expression_change():
    with pytest.raises(ValueError,match='shift count'):
        merge('REG=(0<<(2+1));','REG=(1<<(2+1));','REG=(0<<(2+2));',{'REG'})
