"""Bound project checkpoints for bench edits which cannot be reduced to items.

This is an explicit source snapshot, not an Excel reverse compiler. It owns PLN,
PAT and DEC together, and refuses to merge across a changed generated baseline.
No file extraction, workbook compilation, tester invocation or code execution.
"""
from dataclasses import asdict, replace
import base64
import json
from pathlib import PurePosixPath

from program_gen.render_plan import ArtifactPlan, RenderPlan, TargetKey

SCHEMA = 'mcu.debug-project/1'
EXTENSIONS = ('.pln', '.pat', '.dec')


def source_files(files):
    return {n: v for n, v in files.items() if n.lower().endswith(EXTENSIONS)}


def decode_files(values):
    from program_gen.core.debug_roundtrip import _path, MAX_FILES, MAX_BYTES
    if not isinstance(values, dict) or len(values) > MAX_FILES:
        raise ValueError('工程快照文件结构无效')
    files, seen, size = {}, set(), 0
    for name, value in values.items():
        path = _path(name)
        if path.casefold() in seen:
            raise ValueError('工程快照包含重名路径')
        seen.add(path.casefold())
        raw = base64.b64decode(value, validate=True)
        size += len(raw)
        if size > MAX_BYTES:
            raise ValueError('工程快照展开后过大')
        files[path] = raw
    return files


def hashes(files):
    from program_gen.core.debug_roundtrip import _digest, _text
    # Line ending conversions do not constitute an engineering configuration change.
    return {n: _digest(_text(v).encode()) for n, v in sorted(source_files(files).items())}


def compile_project(analysis, name):
    from program_gen.core.debug_roundtrip import _binding, _package, _change, _text
    base = _package(decode_files(analysis['_baseFiles']))
    edited = _package(decode_files(analysis['_editedFiles']))
    if not any(n.lower().endswith('.dec') for n in base.files) or not any(n.lower().endswith('.dec') for n in edited.files):
        raise ValueError('工程快照需要原始及调试包中的 PIN DEC，请使用完整 ZIP')
    for path in base.files.keys() | edited.files.keys():
        if path.lower().endswith(EXTENSIONS + ('.json', '.txt', '.md')):
            continue
        if base.files.get(path) != edited.files.get(path):
            raise ValueError('工程快照尚不支持此工程资源，请单独维护：' + path)
    changes = []
    left, right = source_files(base.files), source_files(edited.files)
    for path in sorted(left.keys() | right.keys()):
        before, after = left.get(path), right.get(path)
        if before == after:
            continue
        change = _change('project-source', path, _text(before) if before is not None else None,
                         _text(after) if after is not None else None,
                         'added' if before is None else 'removed' if after is None else 'modified')
        change['mode'] = 'snapshot'
        changes.append(change)
    if not changes:
        raise ValueError('工程快照没有源码改动')
    return {'schema': SCHEMA, 'scope': 'project', 'name': name.strip(),
            'target': analysis['target'], 'targetId': analysis['targetId'],
            'binding': _binding(base), 'baseFiles': analysis['_baseFiles'],
            'editedFiles': {n: base64.b64encode(v).decode() for n, v in right.items()},
            'baselineHashes': hashes(base.files), 'outputHashes': hashes(right),
            'changes': changes, 'resolutions': {}, 'omitted': [], 'unsupported': [],
            'coverage': {'pln': '完整源程序，含 TEST_PRO、全局配置和原始编号',
                         'pat': '全部 Pattern 源文件', 'dec': '完整针卡与分组定义',
                         'excluded': '不携带厂商编译缓存、二进制与运行记录；不回写 Excel'},
            'validation': {'imported': True, 'compiled': False, 'hardware': False}}


def project_from_data(data):
    from program_gen.core.debug_roundtrip import _binding, _package
    if data.get('scope') != 'project' or not isinstance(data.get('name'), str) or not 0 < len(data['name'].strip()) <= 120:
        raise ValueError('工程快照结构无效')
    target = TargetKey(**data['target'])
    if target.platform != 'chroma':
        raise ValueError('工程快照仅支持 Chroma')
    base = _package(decode_files(data['baseFiles']))
    edited = _package(decode_files(data['editedFiles']))
    if base.program_path != target.program_name + '.pln' or edited.program_path != base.program_path:
        raise ValueError('工程快照目标与程序名不一致')
    if (data['binding'] != _binding(base) or data['baselineHashes'] != hashes(base.files)
            or data['outputHashes'] != hashes(edited.files)):
        raise ValueError('工程快照来源或内容指纹不一致')
    if set(source_files(edited.files)) != set(edited.files):
        raise ValueError('工程快照输出只能包含 PLN/PAT/DEC')
    # Rebuild executable changes rather than trusting serialized change lists,
    # conflict decisions, targetId or someone else's compilation status.
    return compile_project({'target': asdict(target), 'targetId': target.identity,
                            '_baseFiles': data['baseFiles'], '_editedFiles': data['editedFiles']}, data['name'])


def verify_output(package, profile):
    if hashes(package.files) != profile['outputHashes']:
        raise ValueError('原始工程包与携带的工程快照不一致，请使用未修改的基线包')


def apply_project(plan, profile):
    from program_gen.core.debug_roundtrip import _package, _binding, _conflict, _check_dependencies, RoundtripConflict
    conflicts = []
    files = {a.relative_path: a.content for a in plan.artifacts}
    current = _package(files)
    if asdict(plan.target) != profile['target']:
        conflicts.append(_conflict('project:target', '工程快照目标', '工程快照锁定原目标；请重新对比，不允许跨目标强制复用',
                                   json.dumps(profile['target']), '', json.dumps(asdict(plan.target)), resolvable=False))
    expected, actual = profile['baselineHashes'], hashes(files)
    changed = [n for n in sorted(expected.keys() | actual.keys()) if expected.get(n) != actual.get(n)]
    configuration = profile['binding'].get('@configuration')
    if configuration and configuration != _binding(current).get('@configuration'):
        changed.append('通信引脚 / Site / 存储布局来源记录')
    if changed:
        conflicts.append(_conflict('project:baseline', '工程快照基线',
                                   '新生成源码/硬件配置已改变，请重新对比工程快照：' + ', '.join(changed),
                                   json.dumps(expected), '', json.dumps(actual), resolvable=False))
    if conflicts:
        raise RoundtripConflict(conflicts)
    output = decode_files(profile['editedFiles'])
    edited = _package(output)
    for name in output:
        if name.lower().endswith('.pat') and len(PurePosixPath(name).stem) > 32:
            conflicts.append(_conflict('project:name:' + name, name, 'Pattern 名称超过32字符', '', '', '', resolvable=False))
    # Reuse the same conservative completeness gate, including pin definitions
    # from the selected output DEC rather than the mother's old pin map.
    dependency_profile = dict(profile, changes=[{'kind': 'resource', 'name': n} for n in output if n.lower().endswith('.pat')])
    _check_dependencies(edited.text, output, dependency_profile, conflicts)
    from program_gen.core.chroma_source import functions, test_names
    missing_tests = test_names(edited.text) - set(functions(edited.text))
    if missing_tests:
        conflicts.append(_conflict('project:flow', '工程快照流程', 'TEST_PRO 引用了缺失测试函数：' + ','.join(sorted(missing_tests)), '', '', '', resolvable=False))
    if conflicts:
        raise RoundtripConflict(conflicts)
    artifacts = []
    for artifact in plan.artifacts:
        if artifact.relative_path.lower().endswith(EXTENSIONS) or artifact.relative_path in ('roundtrip-profile.json', 'roundtrip-applied.json'):
            continue
        artifacts.append(artifact)
    originals = {a.relative_path: a for a in plan.artifacts}
    for name, content in output.items():
        prior = originals.get(name)
        blocker = ('ROUNDTRIP:UNVERIFIED:' + profile['name'],)
        artifacts.append(replace(prior, content=content, release_blockers=prior.release_blockers + blocker)
                         if prior else ArtifactPlan(name, content, 'RESOURCE', ('roundtrip-project',), release_blockers=blocker))
    # The baseline is the compiled mother, not the edited pin map. This source
    # profile allows another bench cycle to recover the same canonical baseline.
    receipt = {'schema': SCHEMA, 'scope': 'project', 'name': profile['name'],
               'target': profile['target'], 'coverage': profile['coverage'],
               'baselineHashes': expected, 'outputHashes': profile['outputHashes'],
               'validation': {'imported': True, 'compiled': False, 'hardware': False}}
    for name, data in (('roundtrip-profile.json', profile), ('roundtrip-applied.json', receipt)):
        artifacts.append(ArtifactPlan(name, json.dumps(data, ensure_ascii=False, indent=2).encode(), 'METADATA', ('roundtrip-project',)))
    return RenderPlan.from_artifacts(plan.target, tuple(artifacts))
