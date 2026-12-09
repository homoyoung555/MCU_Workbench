import pandas as pd
import pytest
from program_gen.core.freq_test import _case,FreqTestCompileError

def case(source='HCLK',output=187500):
    return _case(192,'PCD102',('RCC',13,{'source':source,'mul':'/','div':1,'down_limit':185.625,'up_limit':189.375,'step':'/','output_hz':output}),pd.DataFrame())

def test_symbolic_bus_frequency_uses_explicit_output_not_guessed_base():
    value=case()
    assert (value.source,value.target,value.unit,value.low_limit,value.high_limit)==('HCLK',187.5,'KHz',185.625,189.375)

@pytest.mark.parametrize('output',[None,'/',0,-1,float('inf'),True])
def test_symbolic_bus_requires_positive_explicit_output(output):
    with pytest.raises(FreqTestCompileError):case(output=output)

def test_unknown_symbol_is_still_rejected():
    with pytest.raises(FreqTestCompileError):case('MYSTERY')
