"""A debug import must survive regeneration without taking ownership of FLOW."""
import io
import json
import zipfile
from dataclasses import replace

import pytest

from program_gen.core.debug_roundtrip import (
    RoundtripConflict, analyze_packages, apply_profile, compile_profile, load_package,
    profile_from_json,
)
from program_gen.render_plan import ArtifactPlan, RenderPlan, TargetKey


TARGET = TargetKey('chroma', 'CP1', 'production', 'V_TEST_CP1')
BASE = '''int value[MAX_SITE];
POWER_ON(double v) { WAIT(2mS); }
My_Verify()
{
  TEST_NUM=100;
  POWER_ON(3.3V);
  JUDGE_V_PPMU(TP, 0.9V, 1.1V, 2mS,16,AVE,50uS,,);
}
Other_Test() { WAIT(1mS); }
TEST_PRO{
 My_Verify ? : #C(1,2);
 Other_Test ? : #C(3,4);
}
'''


def plan(text=BASE, **files):
    artifacts = [ArtifactPlan('V_TEST_CP1.pln', text.encode('gbk'), 'SOURCE', ('test',)),
                 ArtifactPlan('pin.dec', b'TP PD9 SITE1', 'RESOURCE', ('pins',))]
    artifacts += [ArtifactPlan(k, v.encode('ascii'), 'RESOURCE', ('test',)) for k, v in files.items()]
    return RenderPlan.from_artifacts(TARGET, tuple(artifacts))


def package(text=BASE, **files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        for artifact in plan(text, **files).artifacts:
            z.writestr('CP1/' + artifact.relative_path, artifact.content)
    return load_package(stream.getvalue(), 'program.zip')


def profile(edited, *, mode='custom', **files):
    analysis = analyze_packages(package(**files), package(edited, **files), TARGET)
    ids = [c['id'] for c in analysis['changes']]
    return compile_profile(analysis, ids, {i: mode for i in ids}, 'Debug')


def source(result):
    return result.artifact('V_TEST_CP1.pln').content.decode('gbk').replace('\r', '')


def test_parameter_wait_insert_preserves_unrelated_new_generation_and_conflicts():
    edited = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(30mS);').replace('0.9V', '0.85V')
    stored = profile_from_json(json.dumps(profile(edited, mode='parameter')).encode())
    fresh = BASE.replace('16,AVE', '8,AVE').replace('WAIT(1mS)', 'WAIT(7mS)')
    result = source(apply_profile(plan(fresh), stored))
    assert 'WAIT(30mS)' in result and '0.85V' in result and '8,AVE' in result and 'WAIT(7mS)' in result
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(40mS);')), stored)


def test_wait_extractor_rejects_non_wait_logic_and_ambiguous_anchor_count():
    from program_gen.core.chroma_source import parameter_changes
    assert not parameter_changes(BASE, BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); if(value[0]) WAIT(20mS);'))
    stored = profile(BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(20mS);'), mode='parameter')
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); POWER_ON(3.3V);')), stored)


def test_custom_body_survives_and_new_flow_schedule_and_test_number_remain_owned_by_flow():
    custom = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V);\n  WAIT(10mS);')
    stored = profile(custom)
    fresh = BASE.replace('TEST_NUM=100;', 'TEST_NUM=800;').replace('#C(1,2)', '#C(9,10)')
    result = source(apply_profile(plan(fresh), stored))
    assert 'WAIT(10mS)' in result and 'TEST_NUM=800' in result and '#C(9,10)' in result
    assert 'TEST_NUM=100' not in result


def test_parameter_json_merges_an_unrelated_fresh_limit_change():
    stored = profile(BASE.replace('16,AVE', '8,AVE'), mode='parameter')
    result = source(apply_profile(plan(BASE.replace('0.9V', '0.95V')), stored))
    assert '0.95V, 1.1V, 2mS,8,AVE,50uS' in result


def test_conflicting_parameter_requires_explicit_resolution_bound_to_current_content():
    stored = profile(BASE.replace('16,AVE', '8,AVE'), mode='parameter')
    with pytest.raises(RoundtripConflict) as caught:
        apply_profile(plan(BASE.replace('16,AVE', '4,AVE')), stored)
    conflict = caught.value.conflicts[0]
    stored['resolutions'] = {conflict['id']: {'choice': 'custom', 'fingerprint': conflict['fingerprint']}}
    assert '8,AVE' in source(apply_profile(plan(BASE.replace('16,AVE', '4,AVE')), stored))
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(BASE.replace('16,AVE', '2,AVE')), stored)


def test_whole_function_conflict_and_generated_choice_do_not_mutate_stored_custom_source():
    stored = profile(BASE.replace('WAIT(2mS)', 'WAIT(5mS)'))
    with pytest.raises(RoundtripConflict) as caught:
        apply_profile(plan(BASE.replace('WAIT(2mS)', 'WAIT(6mS)')), stored)
    c = caught.value.conflicts[0]
    stored['resolutions'] = {c['id']: {'choice': 'generated', 'fingerprint': c['fingerprint']}}
    assert 'WAIT(6mS)' in source(apply_profile(plan(BASE.replace('WAIT(2mS)', 'WAIT(6mS)')), stored))
    assert stored['changes'][0]['after'].find('WAIT(5mS)') >= 0


def test_missing_new_pattern_is_rejected_and_including_it_closes_dependency():
    edited = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V);\n JUDGE_PAT(new_pat,__new_pat);')
    stored = profile(edited)
    with pytest.raises(RoundtripConflict, match='依赖'):
        apply_profile(plan(), stored)
    analysis = analyze_packages(package(), package(edited, **{'pat/new_pat.pat': 'SPM_PATTERN(new_pat) {\n*01*;\n}'}), TARGET)
    stored = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Patterns')
    assert apply_profile(plan(), stored).artifact('pat/new_pat.pat').content


def test_new_helper_and_array_declaration_are_preserved_with_their_consumer():
    edited = BASE.replace('int value[MAX_SITE];', 'int value[MAX_SITE];\nint debug_value[MAX_SITE];')
    edited = edited.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V);\n  custom_helper();')
    edited = edited.replace('TEST_PRO{', 'custom_helper() { debug_value[SOCKET]=1; }\nTEST_PRO{')
    stored = profile(edited)
    result = source(apply_profile(plan(), stored))
    assert 'int debug_value[MAX_SITE];' in result and 'custom_helper()' in result


def test_changed_schedule_is_reported_and_cannot_be_silently_saved():
    analysis = analyze_packages(package(), package(BASE.replace('#C(1,2)', '#C(7,8)')), TARGET)
    assert analysis['unsupported']
    with pytest.raises(ValueError):
        compile_profile(analysis, [], {}, 'Silent import')


def test_source_parser_does_not_confuse_comments_strings_or_nested_braces_with_functions():
    edited = BASE.replace('WAIT(2mS);', 'WAIT(2mS); /* } FAKE() { */\n printf("} fake() { ");')
    analysis = analyze_packages(package(), package(edited), TARGET)
    assert [c['name'] for c in analysis['changes']] == ['POWER_ON']


def test_other_target_is_not_silently_reused_and_pin_change_conflicts():
    stored = profile(BASE.replace('16,AVE', '8,AVE'))
    artifacts = tuple(replace(a, content=b'TP PE3 SITE1') if a.relative_path == 'pin.dec' else a for a in plan().artifacts)
    with pytest.raises(RoundtripConflict):
        apply_profile(RenderPlan.from_artifacts(TARGET, artifacts), stored)
    with pytest.raises(RoundtripConflict):
        apply_profile(RenderPlan.from_artifacts(replace(TARGET, cp='CP3'), plan().artifacts), stored)


def test_export_import_has_no_execution_or_inherited_validation_and_rechecks_schema():
    stored = profile(BASE.replace('16,AVE', '8,AVE'))
    stored['validation'] = {'imported': True, 'compiled': True, 'hardware': True}
    restored = profile_from_json(json.dumps(stored).encode())
    assert restored['validation'] == {'imported': True, 'compiled': False, 'hardware': False}
    assert '8,AVE' in source(apply_profile(plan(), restored))
    with pytest.raises(ValueError):
        profile_from_json(b'{"schema":"unknown"}')


@pytest.mark.parametrize('name', ['../outside.pln', '/absolute.pln', 'C:/outside.pln', 'a/../b.pln'])
def test_archive_paths_cannot_escape_the_package(name):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr(name, BASE)
    with pytest.raises(ValueError):
        load_package(stream.getvalue(), 'bad.zip')


@pytest.mark.parametrize('initial', ['// debug entry\n TEST_NUM=100;', '', 'TEST_NUM=100+1;'])
def test_custom_comments_or_missing_initialization_cannot_override_flow_test_number(initial):
    stored = profile(BASE.replace('TEST_NUM=100;', initial).replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(10mS);'))
    result = source(apply_profile(plan(BASE.replace('TEST_NUM=100;', 'TEST_NUM=800;')), stored))
    assert 'TEST_NUM=800;' in result and 'TEST_NUM=100' not in result


def test_undefined_scalar_read_and_removed_global_are_rejected():
    stored = profile(BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(missing_delay);'))
    with pytest.raises(RoundtripConflict, match='missing_delay'):
        apply_profile(plan(), stored)
    stored = profile(BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); value[0]=1;'))
    with pytest.raises(RoundtripConflict, match='value'):
        apply_profile(plan(BASE.replace('int value[MAX_SITE];', '')), stored)


def test_declared_value_collision_respects_custom_choice():
    stored = profile(BASE.replace('int value[MAX_SITE];', 'int value[MAX_SITE];\nint threshold=2;'))
    current = plan(BASE.replace('int value[MAX_SITE];', 'int value[MAX_SITE];\nint threshold=3;'))
    with pytest.raises(RoundtripConflict) as caught:
        apply_profile(current, stored)
    conflict = caught.value.conflicts[0]
    stored['resolutions'] = {conflict['id']: {'choice': 'custom', 'fingerprint': conflict['fingerprint']}}
    result = source(apply_profile(current, stored))
    assert 'threshold=2;' in result and 'threshold=3;' not in result


@pytest.mark.parametrize('pattern', ['/* no pattern export */\n*01*;', '/* SPM_PATTERN(test_pat) */\n*01*;', 'SPM_PATTERN(wrong) { *01*; }', '"SPM_PATTERN(test_pat) {"\n*01*;'])
def test_pattern_export_must_exist_outside_comments_and_match_name(pattern):
    edited = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); JUDGE_PAT(test_pat,__test_pat);')
    analysis = analyze_packages(package(), package(edited, **{'pat/test_pat.pat': pattern}), TARGET)
    stored = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Invalid Pattern')
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(), stored)


def test_missing_plain_pattern_label_and_deleting_a_used_helper_are_rejected():
    edited = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); JUDGE_PAT(test_pat,missing_end);')
    analysis = analyze_packages(package(), package(edited, **{'pat/test_pat.pat': 'SPM_PATTERN(test_pat) {\nreal_end:\n*01*;\n}'}), TARGET)
    stored = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Labels')
    with pytest.raises(RoundtripConflict, match='missing_end'):
        apply_profile(plan(), stored)
    stored = profile(BASE.replace('POWER_ON(double v) { WAIT(2mS); }', ''))
    with pytest.raises(RoundtripConflict, match='POWER_ON'):
        apply_profile(plan(), stored)


def test_parameter_instruction_insertions_do_not_shift_the_override_silently():
    stored = profile(BASE.replace('WAIT(2mS)', 'WAIT(5mS)'), mode='parameter')
    with pytest.raises(RoundtripConflict):
        apply_profile(plan(BASE.replace('WAIT(2mS)', 'WAIT(2mS); WAIT(2mS)')), stored)


def test_common_function_signature_change_checks_existing_callers():
    stored = profile(BASE.replace('POWER_ON(double v)', 'POWER_ON(double v, int flag)'))
    with pytest.raises(RoundtripConflict, match='参数数量'):
        apply_profile(plan(), stored)


def test_comments_inside_changed_function_are_retained():
    stored = profile(BASE.replace('WAIT(2mS);', '/* Debug verified */ WAIT(2mS);'))
    assert 'Debug verified' in source(apply_profile(plan(), stored))


def test_changed_pattern_header_must_use_current_pin_map():
    edited = BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); JUDGE_PAT(test_pat,__test_pat);')
    analysis = analyze_packages(package(), package(edited, **{'pat/test_pat.pat': 'HEADER\nMISSING_PIN;\nSPM_PATTERN(test_pat) {\n*0*;\n}'}), TARGET)
    stored = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Pins')
    with pytest.raises(RoundtripConflict, match='管脚'):
        apply_profile(plan(), stored)


def test_explicit_cross_target_choice_is_bound_to_that_exact_context():
    stored = profile(BASE.replace('16,AVE', '8,AVE'))
    changed = RenderPlan.from_artifacts(replace(TARGET, cp='CP3'), plan().artifacts)
    with pytest.raises(RoundtripConflict) as caught:
        apply_profile(changed, stored)
    c = caught.value.conflicts[0]
    stored['resolutions'] = {c['id']: {'choice': 'custom', 'fingerprint': c['fingerprint']}}
    assert '8,AVE' in source(apply_profile(changed, stored))
    with pytest.raises(RoundtripConflict):
        apply_profile(RenderPlan.from_artifacts(replace(TARGET, cp='CP2'), plan().artifacts), stored)


def test_second_debug_cycle_keeps_previously_imported_changes():
    initial = BASE.replace('WAIT(2mS);', 'WAIT(5mS);').replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); WAIT(10mS);')
    first = apply_profile(plan(), profile(initial))
    def pack_result(result, edited=False):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as z:
            for artifact in result.artifacts:
                data = artifact.content
                if edited and artifact.relative_path.endswith('.pln'):
                    data = data.replace(b'16,AVE', b'8,AVE')
                z.writestr(artifact.relative_path, data)
        return load_package(stream.getvalue(), 'next.zip')
    analysis = analyze_packages(pack_result(first), pack_result(first, True), TARGET)
    assert {c['name'] for c in analysis['changes']} == {'POWER_ON', 'My_Verify'}
    assert analysis['warnings']
    second = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Second cycle')
    result = source(apply_profile(plan(), second))
    assert 'WAIT(5mS)' in result and 'WAIT(10mS)' in result and '8,AVE' in result


def test_real_machine_package_ignores_compiled_outputs_before_source_file_limit():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('V_TEST_CP1.pln', BASE)
        z.writestr('pat/pin.dec', 'TP PD9 SITE1')
        for i in range(2100):
            z.writestr('pat/compiled_' + str(i) + '.pdt', b'not source')
        z.writestr('.V_TEST_CP1/V_TEST_CP1_body.cpp', b'compiler-generated CPP')
        z.writestr('.V_TEST_CP1/tool.exe', b'never execute')
    imported = load_package(stream.getvalue(), 'machine.zip')
    assert set(imported.files) == {'V_TEST_CP1.pln', 'pat/pin.dec'}
    assert len(imported.ignored_files) == 2102


def test_pin_change_is_visible_as_unsupported_instead_of_hiding_other_differences():
    original = package()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('V_TEST_CP1.pln', BASE.replace('16,AVE', '8,AVE'))
        z.writestr('pat/pin.dec', 'TP PD9 SITE1\nUR_LDO=1=UR;')
    edited = load_package(stream.getvalue(), 'edited.zip')
    analysis = analyze_packages(original, edited, TARGET)
    assert analysis['changes'] and any('PIN' in v['reason'] for v in analysis['unsupported'])
    with pytest.raises(ValueError, match='确认'):
        compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Pins')
    stored = compile_profile(analysis, [c['id'] for c in analysis['changes']], {}, 'Pins', True)
    assert '8,AVE' in source(apply_profile(plan(), stored))
    assert not any(n == 'pat/pin.dec' for n in stored['baseFiles'])


def test_json_reimport_preserves_explicitly_omitted_and_unsupported_audit():
    edited = BASE.replace('16,AVE', '8,AVE').replace('WAIT(1mS);', 'WAIT(7mS);').replace('int value[MAX_SITE];', 'int value[MAX_SITE+1];')
    analysis = analyze_packages(package(), package(edited), TARGET)
    selected = [c['id'] for c in analysis['changes'] if c['name'] == 'My_Verify']
    stored = compile_profile(analysis, selected, {}, 'Partial', True)
    assert stored['omitted'] and stored['unsupported']
    restored = profile_from_json(json.dumps(stored).encode())
    assert restored['omitted'] == stored['omitted']
    assert restored['unsupported'] == stored['unsupported']
