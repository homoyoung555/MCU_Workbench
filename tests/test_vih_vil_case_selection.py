from types import SimpleNamespace
import pytest

def test_explicit_case_selection_and_legacy_default():
    from program_gen.core.vih_vil import _selected_cases
    assert _selected_cases('/',0)==('LL','HH','HL','LH')
    assert _selected_cases('LL+HH',0)==('LL','HH')
    with pytest.raises(ValueError):_selected_cases('HH+HH',0)

def test_renderers_respect_selected_case_polarity():
    from program_gen.core.vih_vil import SwdVihVilPlan
    from program_gen.platforms.s100.vih_vil_renderer import render_vih_vil as s100
    from program_gen.platforms.chroma.vih_vil_renderer import render_vih_vil as chroma
    plan=SwdVihVilPlan(0,(0,),'CP3','IO',None,'VCC_TYP','PCD102',config_pattern='INIT',capture_patterns=('ONLY_HH',),cases=('HH',))
    facts=SimpleNamespace(platform='s100',cp='CP3',pin_groups=SimpleNamespace(vih_vil_odd=('A',),vih_vil_even=('B',)))
    text=s100(plan,'IO',1,facts).content
    assert 'ONLY_HH:START' in text and 'VILVIH_ODD,_C_VCC_TYP,' in text
    facts.platform='chroma'
    assert 'PIN_MODE(VILVIH_ODD,F1' in chroma(plan,'IO',1,facts).content

