"""Fail closed when preserved edits or serialized program output are lost."""
from program_gen.core.chroma_source import functions, declaration_ranges
from program_gen.core.debug_roundtrip import _package, _digest


def verify_preserved_changes(profile, plan, projected_ids, dependent_names=()):
    # Projected operations have their own source/sequence/word proof. Check the
    # remaining imported functions, globals and resources against their evidence.
    from gui.roundtrip_writeback import _same_source
    files={a.relative_path:a.content for a in plan.artifacts}
    package=_package(files)
    import base64
    from program_gen.core.debug_incremental import replay,flow_rows
    reference=_package(replay(_package({n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}),profile['changes']))
    expected_order=flow_rows(reference.text)[1]
    actual_order=flow_rows(package.text)[1]
    if [n for n in actual_order if n in expected_order]!=expected_order:
        raise ValueError('回写后测试执行顺序未还原，未保存')
    bodies=functions(package.text); declarations=declaration_ranges(package.text)
    checked=[]
    for c in profile['changes']:
        if c['id'] in projected_ids or c['name'] in dependent_names:continue
        name=c['name'];kind=c['kind'];expected=c.get('after')
        if kind=='function':
            actual=bodies[name].source if name in bodies else None
            same=(actual is None) if expected is None else actual is not None and _same_source(actual,expected)
        elif kind=='global':
            actual=declarations.get(name,(0,0,None))[2]
            same=(actual is None) if expected is None else actual is not None and _same_source(actual,expected)
        elif kind=='resource':
            actual=files.get(name)
            same=(actual is None) if expected is None else actual is not None and _digest(actual)==expected
        else:continue
        if not same:raise ValueError('回写后剩余改动未完整还原，未保存：'+name)
        checked.append(name)
    return {'preservedChangesChecked':len(checked),'items':checked,'executionOrderChecked':len(expected_order)}


def verify_reload(before, after):
    def program_files(plan):
        return {a.relative_path:a.content for a in plan.artifacts if a.relative_path.lower().endswith(('.pln','.pat','.dec'))}
    left,right=program_files(before),program_files(after)
    changed=[n for n in left.keys()|right.keys() if left.get(n)!=right.get(n)]
    if changed:raise ValueError('保存重载后程序不一致，未保存：'+', '.join(sorted(changed)[:8]))
    return {'reloadMatches':True,'programFilesChecked':len(left)}
