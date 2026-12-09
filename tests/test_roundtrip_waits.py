from types import SimpleNamespace
import pytest
from gui.roundtrip_writeback import prepare_writeback


def proposal(item='Sense_A',kind='verify',recipe='ENTER-JUDGE',suffix='Verify',old_wait='',new_wait='WAIT(10mS);',paired=True):
    cols=['CP NO','item','type','mode','Recipe','meas pin','UNIT','low_range(%)','high_range(%)']
    vals=['CP2',item,kind,'fbist',recipe,'TP','V','1','2']
    e=SimpleNamespace(sha256='x',by_name={'FLOW':{'columns':[{'label':v} for v in cols],'rows':[[],[{'value':v} for v in vals]]}})
    pat='enter_'+item.lower()+('_verify' if kind=='verify' else '')
    before=f'{item}_{suffix}(){{JUDGE_PAT({pat},__{pat});{old_wait}MEAS();}}'
    after=before.replace(';'+old_wait+'MEAS',';'+new_wait+'MEAS')
    c={'id':'x','kind':'function','name':item+'_'+suffix,'before':before,'after':after}
    changes=[c]
    if kind=='trim' and paired:
        changes.append(dict(c,id='y',name=item+'_Dac_Loop',before=before.replace('_Trim()','_Dac_Loop()'),after=after.replace('_Trim()','_Dac_Loop()')))
    return e,{'scope':'incremental','target':{'cp':'CP2'},'changes':changes}


@pytest.mark.parametrize('item',['Sense_A','VoltageB','VrefbufCustom'])
def test_enter_wait_is_written_to_recipe_for_any_item(item):
    e,p=proposal(item)
    q=prepare_writeback(e,p)
    assert q['changes'][0]['value']=='ENTER(WAIT=10MS)-JUDGE'
    assert q['consumed']==['x']


def test_existing_wait_is_updated_and_other_recipe_parameters_preserved():
    e,p=proposal(recipe='ENTER(WAIT=2MS)-JUDGE',old_wait='WAIT(2mS);')
    q=prepare_writeback(e,p)
    assert q['changes'][0]['value']=='ENTER(WAIT=10MS)-JUDGE'


def test_wait_in_conditional_not_promoted_to_unconditional_recipe():
    e,p=proposal(new_wait='if(flag){WAIT(10mS);}')
    assert not prepare_writeback(e,p)['changes']


def test_shared_trim_enter_wait_requires_matching_scan():
    e,p=proposal(kind='trim',recipe='ENTER-TRIM-JUDGE',suffix='Trim',paired=False)
    assert not prepare_writeback(e,p)['changes']
    e,p=proposal(kind='trim',recipe='ENTER-TRIM-JUDGE',suffix='Trim')
    assert prepare_writeback(e,p)['changes'][0]['value']=='ENTER(WAIT=10MS)-TRIM-JUDGE'


def test_trim_search_and_final_wait_have_distinct_recipe_owners():
    e,p=proposal(kind='trim',recipe='ENTER-TRIM-JUDGE',suffix='Trim')
    for c in p['changes']:
        c['before']=c['before'].replace('MEAS();','set_sense_a_trim_data(trimDac);set_sense_a_trim_data(SENSE_A_DAC_FINAL);')
        c['after']=c['before'].replace('trim_data(trimDac);','trim_data(trimDac);WAIT(2mS);').replace('trim_data(SENSE_A_DAC_FINAL);','trim_data(SENSE_A_DAC_FINAL);WAIT(5mS);')
    q=prepare_writeback(e,p)
    assert q['changes'][0]['value']=='ENTER-TRIM(SWAIT=2MS)-JUDGE(SWAIT=5MS)'
    assert set(q['consumed'])=={'x','y'}


def test_blank_standard_verify_recipe_can_express_enter_wait():
    e,p=proposal(recipe=None)
    assert prepare_writeback(e,p)['changes'][0]['value']=='ENTER(WAIT=10MS)-JUDGE'


def test_shared_trim_disagreement_does_not_write_recipe():
    e,p=proposal(kind='trim',recipe='ENTER-TRIM-JUDGE',suffix='Trim')
    p['changes'][1]['after']=p['changes'][1]['after'].replace('10mS','20mS')
    assert not prepare_writeback(e,p)['changes']


def test_explicit_enter_pattern_is_the_wait_owner():
    e,p=proposal(recipe='ENTER(PATTERN=CustomEnter)-JUDGE')
    for c in p['changes']:
        for key in ('before','after'):c[key]=c[key].replace('enter_sense_a_verify','CustomEnter')
    assert prepare_writeback(e,p)['changes'][0]['value']=='ENTER(PATTERN=CustomEnter,WAIT=10MS)-JUDGE'


def test_recipe_old_wait_conflict_does_not_overwrite_cell():
    e,p=proposal(recipe='ENTER(WAIT=3MS)-JUDGE',old_wait='WAIT(2mS);')
    assert not prepare_writeback(e,p)['changes']


def test_native_trim_uses_distinct_search_and_final_waits():
    from dataclasses import replace
    from flow_recipe import RecipeDuration
    from tests.test_chroma_mldps_trim import _spec,_blocks
    spec=_spec()
    spec=replace(spec,operations=tuple(replace(op,set_wait=RecipeDuration(2 if op.kind=='TRIM' else 5,'MS')) if op.kind in ('TRIM','JUDGE') else op for op in spec.operations))
    for text in _blocks(spec):
        assert 'WAIT(2mS);' in text
        assert 'WAIT(5mS);' in text
        assert text.index('WAIT(2mS);')<text.index('WAIT(5mS);')


def test_unspecified_final_wait_preserves_legacy_trim_wait():
    from dataclasses import replace
    from flow_recipe import RecipeDuration
    from tests.test_chroma_mldps_trim import _spec,_blocks
    spec=_spec()
    spec=replace(spec,operations=tuple(replace(op,set_wait=RecipeDuration(2,'MS')) if op.kind=='TRIM' else op for op in spec.operations))
    for text in _blocks(spec):assert text.count('WAIT(2mS);')>=2
