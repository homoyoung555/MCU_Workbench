import pytest
from tests.test_debug_roundtrip import BASE,plan
from tests.test_debug_incremental import profile


def test_preserved_function_edit_must_survive_generation():
    from gui.roundtrip_delivery import verify_preserved_changes
    edited=BASE.replace('16,AVE','8,AVE')
    p=profile(edited)
    assert verify_preserved_changes(p,plan(edited),set())
    with pytest.raises(ValueError,match='My_Verify'):
        verify_preserved_changes(p,plan(),set())


def test_preserved_resource_bytes_must_survive_generation():
    from gui.roundtrip_delivery import verify_preserved_changes
    p=profile(BASE,{'pat/New.pat':b'HEADER TP; SPM_PATTERN(New){*1*;}'})
    with pytest.raises(ValueError,match='pat/New.pat'):
        verify_preserved_changes(p,plan(),set())
    assert verify_preserved_changes(p,plan(**{'pat/New.pat':'HEADER TP; SPM_PATTERN(New){*1*;}'}),set())


def test_reload_must_preserve_all_program_artifacts_and_file_set():
    from gui.roundtrip_delivery import verify_reload
    assert verify_reload(plan(),plan())
    with pytest.raises(ValueError,match='重载'):
        verify_reload(plan(),plan(BASE.replace('16,AVE','8,AVE')))
    with pytest.raises(ValueError,match='重载'):
        verify_reload(plan(),plan(**{'pat/extra.pat':'data'}))


def test_unchanged_functions_do_not_hide_changed_execution_order():
    from gui.roundtrip_delivery import verify_preserved_changes
    edited=BASE.replace('16,AVE','8,AVE');p=profile(edited)
    wrong=edited.replace(' My_Verify ? : #C(1,2);\n Other_Test ? : #C(3,4);',' Other_Test ? : #C(3,4);\n My_Verify ? : #C(1,2);')
    with pytest.raises(ValueError,match='顺序'):verify_preserved_changes(p,plan(wrong),set())
