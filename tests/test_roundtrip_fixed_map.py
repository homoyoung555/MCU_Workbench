import base64
from types import SimpleNamespace
import pytest

LABELS = ['Word No.', 'line', 'bit[31:16]', 'bit[15:0]', 'data type', 'CP Data[31:0]', 'CP addr map', 'description']


def setup_case(extra='', high=False):
    row = ['page_a', 'CP2/3', 'bit[15:0]的反码', 'OTHER_REG[15:0]', 'lable', "32'hFFFB_0004", "4'h0,DAC[7:0],4'h4", "{4'h0,REAL_DAC[7:0],4'h4}"]
    if high:
        row[2:4] = ['OTHER_REG[15:0]', 'bit[31:16]的反码']
        row[5] = "32'h0004_FFFB"
    editor = SimpleNamespace(by_name={'ADDR_MAP': {'columns': [{'label': s} for s in LABELS], 'rows': [[]]+[[{'value': v} for v in row]]}})
    before = 'Any_Test(){REG_OTHER_REG[SOCKET]=(0<<12)+(VALUE[SOCKET]<<4)+(4<<0);}'
    after = before.replace('(0<<12)', '(2<<12)')
    change = {'id': 'f1', 'kind': 'function', 'name': 'Any_Test', 'before': before, 'after': after}
    profile = {'target': {'cp': 'CP2'}, 'changes': [change], 'baseFiles': {'x.pln': base64.b64encode((before+'\n'+extra).encode()).decode()}}
    result = {'changes': [], 'projections': [], 'consumed': [], 'unresolved': []}
    return editor, profile, result


@pytest.mark.parametrize('high,word', [(False,"32'hDFFB_2004"),(True,"32'h2004_DFFB")])
def test_fixed_literal_updates_map_default_and_complement_without_product_names(high, word):
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case(high=high)
    q=extend_fixed_maps(e,p,q)
    values={v['cell']:v['value'] for v in q['changes']}
    assert values=={'F2':word,'G2':"4'h2,DAC[7:0],4'h4",'H2':"{4'h2,REAL_DAC[7:0],4'h4}"}
    assert q['consumed']==['f1']
    assert q['fixedMapUpdates'][0]['cps']==['CP2','CP3']


def test_shared_consumer_with_old_literal_blocks_global_writeback():
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case('Other(){REG_OTHER_REG[SOCKET]=(0<<12)+(VALUE[SOCKET]<<4)+(4<<0);}')
    q=extend_fixed_maps(e,p,q)
    assert not q['changes'] and '共享' in q['unresolved'][-1]['reason']


@pytest.mark.parametrize('replacement', ['(16<<12)', '(2<<11)', '(CALL()<<12)'])
def test_invalid_width_shift_or_executable_expression_does_not_project(replacement):
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case()
    p['changes'][0]['after']=p['changes'][0]['before'].replace('(0<<12)',replacement)
    q=extend_fixed_maps(e,p,q)
    assert not q['changes']


def test_dynamic_field_modification_not_promoted_to_default():
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case()
    p['changes'][0]['after']=p['changes'][0]['after'].replace('VALUE[SOCKET]','OTHER[SOCKET]')
    assert not extend_fixed_maps(e,p,q)['changes']


def test_contradictory_default_and_map_are_not_silently_repaired():
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case()
    e.by_name['ADDR_MAP']['rows'][1][5]['value']="32'hEFFB_1004"
    assert not extend_fixed_maps(e,p,q)['changes']


def test_description_named_defaults_keep_their_text_and_width():
    from gui.roundtrip_fixed_map import rewrite_literals
    assert rewrite_literals("{4'h0,CLK[2:0]=0,DAC[4:0],TC[1:0]=1,OTHER[1:0]=0}",{12:(4,0,2)})=="{4'h2,CLK[2:0]=0,DAC[4:0],TC[1:0]=1,OTHER[1:0]=0}"


def test_delivery_gate_checks_unedited_functions_and_pattern_bytes():
    from tests.test_debug_incremental import profile
    from tests.test_debug_roundtrip import BASE,plan
    from gui.roundtrip_fixed_map import verify_fixed_map_equivalence
    from dataclasses import replace
    edited=BASE.replace('0.9V','0.8V');p=profile(edited)
    assert verify_fixed_map_equivalence(p,plan(edited))['fixedMapResourceDifferences']==[]
    with pytest.raises(ValueError,match='Other_Test'):
        verify_fixed_map_equivalence(p,plan(edited.replace('WAIT(1mS)','WAIT(5mS)')))
    fresh=plan(edited);fresh=replace(fresh,artifacts=tuple(replace(a,content=b'changed') if a.relative_path.endswith('.dec') else a for a in fresh.artifacts))
    with pytest.raises(ValueError,match='pin.dec'):
        verify_fixed_map_equivalence(p,fresh)


@pytest.mark.parametrize('mode',['prog','read'])
def test_only_confirmed_word_and_bits_can_change_in_related_patterns(mode):
    from tests.test_pattern_reverse import pattern
    from gui.roundtrip_fixed_map import prove_fixed_map_resources
    before={'pat/p.pat':pattern(0xFFFB0004,mode,word=9)}
    after={'pat/p.pat':pattern(0xDFFB2004,mode,word=9)}
    updates=[{'page':'trim0','word':9,'before':0xFFFB0004,'after':0xDFFB2004}]
    assert prove_fixed_map_resources(before,after,updates)[0]['words'][0]['mask']==0x20002000
    for bad in [pattern(0xDFFB2005,mode,word=9),pattern(0xDFFB2004,mode,word=10),after['pat/p.pat'].replace(b'PD8, PD9',b'PD9, PD8')]:
        with pytest.raises(ValueError):prove_fixed_map_resources(before,{'pat/p.pat':bad},updates)


def test_consistent_shared_consumers_are_projected_together():
    from gui.roundtrip_fixed_map import extend_fixed_maps
    e,p,q=setup_case('Other(){REG_OTHER_REG[SOCKET]=(0<<12)+(VALUE[SOCKET]<<4)+(4<<0);}')
    other=p['changes'][0].copy();other.update(id='f2',name='Other')
    other['before']=other['before'].replace('Any_Test','Other');other['after']=other['after'].replace('Any_Test','Other')
    p['changes'].append(other)
    q=extend_fixed_maps(e,p,q)
    assert len(q['changes'])==3 and set(q['consumed'])=={'f1','f2'}
