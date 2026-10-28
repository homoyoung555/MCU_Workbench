"""Project snapshots retain bench changes without silently merging new mothers."""
import json
from dataclasses import replace

import pytest

from program_gen.core.debug_roundtrip import (
    analyze_packages, apply_profile, compile_profile, profile_from_json, RoundtripConflict,
)
from tests.test_debug_roundtrip import BASE, TARGET, package, plan, source


def snapshot(edited, **files):
    from program_gen.core.debug_roundtrip import _package
    after = dict(package(edited).files)
    after.update({n: v.encode() for n, v in files.items()})
    analysis = analyze_packages(package(), _package(after), TARGET)
    return compile_profile(analysis, [], {}, 'Bench project', scope='project', acknowledge_project=True)


def test_snapshot_keeps_globals_schedule_pin_and_test_numbers_exactly():
    edited = BASE.replace('int value[MAX_SITE];', 'int value[MAX_SITE];\nbool VTEN_FLAG=true;')
    edited = edited.replace('TEST_NUM=100;', 'TEST_NUM=777;').replace(' My_Verify ?', ' //My_Verify ?')
    stored = snapshot(edited, **{'pin.dec': 'TP PD9 SITE1\nUR_LDO=1=UR;'})
    restored = profile_from_json(json.dumps(stored).encode())
    result = apply_profile(plan(), restored)
    assert source(result) == edited
    assert b'UR_LDO' in result.artifact('pin.dec').content
    assert not restored['validation']['compiled']
    assert result.artifact('roundtrip-profile.json')


@pytest.mark.parametrize('changed', [BASE.replace('WAIT(2mS)', 'WAIT(3mS)'), BASE.replace('#C(1,2)', '#C(8,9)')])
def test_snapshot_rejects_new_generated_baseline_without_force_override(changed):
    stored = snapshot(BASE.replace('16,AVE', '8,AVE'))
    with pytest.raises(RoundtripConflict) as caught:
        apply_profile(plan(changed), stored)
    assert not caught.value.conflicts[0]['resolvable']


def test_snapshot_requires_explicit_consent_and_complete_pin_evidence():
    a = analyze_packages(package(), package(BASE.replace('16,AVE', '8,AVE')), TARGET)
    with pytest.raises(ValueError, match='确认'):
        compile_profile(a, [], {}, 'Project', scope='project')
    stored = snapshot(BASE.replace('16,AVE', '8,AVE'))
    with pytest.raises(RoundtripConflict):
        apply_profile(replace(plan(), target=replace(TARGET, cp='CP2')), stored)


def test_snapshot_second_debug_cycle_and_json_tampering():
    from program_gen.core.debug_roundtrip import _package
    first = apply_profile(plan(), snapshot(BASE.replace('16,AVE', '8,AVE')))
    base = _package({a.relative_path: a.content for a in first.artifacts})
    edited_files = dict(base.files)
    edited_files[base.program_path] = source(first).replace('WAIT(2mS)', 'WAIT(9mS)').encode()
    a = analyze_packages(base, _package(edited_files), TARGET)
    second = compile_profile(a, [], {}, 'Second', scope='project', acknowledge_project=True)
    result = source(apply_profile(plan(), profile_from_json(json.dumps(second).encode())))
    assert '8,AVE' in result and 'WAIT(9mS)' in result
    second['binding'] = {}
    with pytest.raises(ValueError):
        profile_from_json(json.dumps(second).encode())


def test_snapshot_does_not_allow_missing_pattern_or_unknown_api():
    stored = snapshot(BASE.replace('WAIT(2mS);', 'NoSuchApi();'))
    with pytest.raises(RoundtripConflict, match='NoSuchApi'):
        apply_profile(plan(), stored)


def test_platform_api_catalog_and_imported_pin_symbols_are_recognized():
    edited = BASE.replace('WAIT(2mS);', 'GetPinChannel("TP",value); FORCE_V_PPMU_X(UR_LDO,0.0V);')
    stored = snapshot(edited, **{'pin.dec': 'TP PD9 SITE1\nUR_LDO=1=UR;'})
    assert 'FORCE_V_PPMU_X' in source(apply_profile(plan(), stored))
