from itertools import permutations
import json
from program_gen.core.debug_incremental import operations,replay,flow_rows,compile_incremental
from program_gen.core.debug_roundtrip import profile_from_json,apply_profile,_binding
from tests.test_debug_roundtrip import package,plan,TARGET,source
from dataclasses import asdict
import base64


def ordered(names):
    return '\n'.join(n+'(){WAIT(1mS);}' for n in 'ABCD')+'\nTEST_PRO{\n'+''.join(' '+n+' ? : #C(1,2);\n' for n in names)+'}\n'


def analysis(before,after):
    a,b=package(before),package(after)
    return {'target':asdict(TARGET),'targetId':TARGET.identity,'_binding':_binding(a),
            '_baseFiles':{n:base64.b64encode(v).decode() for n,v in a.files.items()},
            '_editedFiles':{n:base64.b64encode(v).decode() for n,v in b.files.items()}}


def test_all_reorderings_replay_exactly_including_moved_blocks():
    before=ordered('ABCD');base=package(before)
    for names in permutations('ABCD'):
        target=ordered(names)
        ops=[dict(kind=o.kind,name=o.name,before=o.before,after=o.after,resourceBytes=o.resource_bytes) for o in operations(base,package(target))]
        actual=replay(base,ops)[base.program_path].decode()
        assert flow_rows(actual)[1]==list(names),names


def test_serialized_block_move_survives_generation_and_second_reload():
    p=compile_incremental(analysis(ordered('ABCD'),ordered('CDAB')),'Move block')
    assert p['flowOrderVersion']==2
    result=apply_profile(plan(ordered('ABCD')),profile_from_json(json.dumps(p).encode()))
    assert flow_rows(source(result))[1]==list('CDAB')
    saved=profile_from_json(result.artifact('roundtrip-profile.json').content)
    assert flow_rows(source(apply_profile(plan(ordered('ABCD')),saved)))[1]==list('CDAB')


def test_legacy_order_profile_remains_loadable():
    p=compile_incremental(dict(analysis(ordered('ABCD'),ordered('BACD')),flowOrderVersion=1),'Legacy')
    p.pop('flowOrderVersion',None)
    assert profile_from_json(json.dumps(p).encode())['flowOrderVersion']==1


def test_selected_reference_reimport_keeps_unselected_approved_changes():
    from program_gen.core.debug_incremental import compile_reference_selection
    native=ordered('ABCD').replace('A(){WAIT(1mS);}','A(){WAIT(14mS);}')
    current=ordered('CDAB').replace('D(){WAIT(1mS);}','D(){WAIT(9mS);}')
    reference=ordered('ABCD').replace('A(){WAIT(1mS);}','A(){WAIT(2mS);}')
    p=compile_reference_selection(plan(native),package(current).files,package(reference).files,functions_selected=['A'],restore_order=True)
    result=source(apply_profile(plan(native),profile_from_json(json.dumps(p).encode())))
    assert flow_rows(result)[1]==list('ABCD')
    assert 'A(){WAIT(2mS);}' in result and 'D(){WAIT(9mS);}' in result


def test_order_replay_with_added_and_removed_rows():
    before=ordered('ABC');after=ordered('DCA')
    a=package(before);b=package(after)
    ops=[dict(kind=o.kind,name=o.name,before=o.before,after=o.after,resourceBytes=o.resource_bytes) for o in operations(a,b)]
    assert flow_rows(replay(a,ops)[a.program_path].decode())[1]==list('DCA')
