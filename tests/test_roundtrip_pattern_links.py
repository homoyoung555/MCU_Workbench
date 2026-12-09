from program_gen.core.pattern_reverse_links import reverse_pattern_names


def test_pure_rename_includes_matching_log_but_preserves_unrelated_strings():
    old='F(){DATALOG_MSG="OLD";JUDGE_PAT(OLD,__OLD);PRINT("OLD");}'
    new='F(){DATALOG_MSG="NEW";JUDGE_PAT(NEW,__NEW);PRINT("OLD");}'
    q=reverse_pattern_names(old,new,{'NEW'})
    assert q['mapping']=={'OLD':'NEW'}
    assert q['expected']==new and q['complete']


def test_extra_wait_remains_in_residual_after_name_projection():
    old='F(){JUDGE_PAT(OLD,__OLD);}'
    new='F(){JUDGE_PAT(NEW,__NEW);WAIT(2mS);}'
    q=reverse_pattern_names(old,new,{'NEW'})
    assert q['expected']=='F(){JUDGE_PAT(NEW,__NEW);}'
    assert not q['complete']


def test_missing_resource_and_ambiguous_renames_are_not_projected():
    assert reverse_pattern_names('F(){JUDGE_PAT(A,__A);}', 'F(){JUDGE_PAT(B,__B);}',set()) is None
    assert reverse_pattern_names('F(){JUDGE_PAT(A,__A);JUDGE_PAT(A,__A);}', 'F(){JUDGE_PAT(B,__B);JUDGE_PAT(C,__C);}',{'B','C'}) is None
    assert reverse_pattern_names('F(){JUDGE_PAT(A,__A);JUDGE_PAT(A,__A);}', 'F(){JUDGE_PAT(B,__B);JUDGE_PAT(A,__A);}',{'B'}) is None


def test_cp_wide_link_cannot_rename_an_unchanged_other_user():
    from program_gen.core.pattern_reverse_links import pattern_users_agree
    old={'F':'F(){JUDGE_PAT(A,__A);}','G':'G(){JUDGE_PAT(A,__A);}'}
    after={'F':old['F'].replace('(A,__A)','(B,__B)')}
    assert not pattern_users_agree(old,after,'F',{'A':'B'},{'B'})
    after['G']=old['G'].replace('(A,__A)','(B,__B)')
    assert pattern_users_agree(old,after,'F',{'A':'B'},{'B'})


def test_labels_dynamic_calls_and_deleted_calls_are_not_guessed():
    assert reverse_pattern_names('F(){JUDGE_PAT(A,__A);}', 'F(){JUDGE_PAT(B:st,B:sp);}',{'B'}) is None
    assert reverse_pattern_names('F(){JUDGE_PAT(A,__A);JUDGE_PAT(B,__B);}', 'F(){JUDGE_PAT(C,__C);}',{'C'}) is None


def test_pattern_link_guard_requires_the_saved_workbook():
    from types import SimpleNamespace
    import pytest
    from gui.roundtrip_writeback import validate_writeback_guards
    link={'cp':'CP3','platform':'chroma','item':'Hse_Test','phase':'reverse','role':'config','original':'OLD','pattern':'NEW'}
    p={'writebackPatternLinks':[link]}
    validate_writeback_guards(SimpleNamespace(pattern_links=[link]),p)
    with pytest.raises(ValueError,match='Pattern映射'):validate_writeback_guards(SimpleNamespace(pattern_links=[]),p)


def test_pattern_guards_survive_profile_serialization():
    import json
    from tests.test_debug_incremental import profile
    from tests.test_debug_roundtrip import BASE
    from program_gen.core.debug_roundtrip import profile_from_json
    p=profile(BASE.replace('16,AVE','8,AVE'))
    p['writebackPatternLinks']=[{'cp':'CP1','platform':'chroma','item':'F','phase':'reverse','role':'config','original':'OLD','pattern':'NEW'}]
    assert profile_from_json(json.dumps(p).encode())['writebackPatternLinks']==p['writebackPatternLinks']


def test_frequency_mapping_survives_added_case_but_rejects_ambiguous_limits():
    from program_gen.core.pattern_reverse_links import reverse_frequency_pattern_names
    def case(p,low):return f'JUDGE_PAT({p},__{p});WAIT(3mS);JUDGE_FREQ(PA1,,,,{low}KHz,33KHz,@1MHZ,,50mS,);'
    before='F(){'+case('old',31)+'}'
    after='F(){'+case('new',31)+case('extra',40)+'}'
    q=reverse_frequency_pattern_names(before,after,{'new','extra'})
    assert q['mapping']=={'old':'new'} and not q['complete']
    assert q['expected']=='F(){'+case('new',31)+'}'
    assert reverse_frequency_pattern_names(before,after.replace('40KHz','31KHz'),{'new','extra'}) is None
    assert reverse_frequency_pattern_names(before,after.replace('WAIT(3mS);','if(flag)WAIT(3mS);'),{'new','extra'}) is None
