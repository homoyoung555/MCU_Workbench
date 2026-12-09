"""Compile debug source changes into bounded, serializable customization plans.

No workbook reads, filesystem extraction, Python evaluation or tester execution.
JSON is the authority for imported parameters; it does not pretend to update an
Excel cell whose identity cannot be proved. FLOW retains its scheduling section.
"""
from dataclasses import asdict, dataclass, replace
import base64
import difflib
import hashlib
import io
import json
from pathlib import PurePosixPath
import re
import zipfile

from program_gen.core.chroma_source import (
    calls, declarations, declaration_ranges, flow_owned_body, functions, normalized, outside_functions,
    parameter_changes, restore_test_number, structural_mask, test_names,
    PARAMETER_ARGUMENTS,
)
from program_gen.render_plan import ArtifactPlan, RenderPlan, TargetKey

SCHEMA = 'mcu.debug-roundtrip/1'
MAX_BYTES = 64 * 1024 * 1024
MAX_FILES = 2000
MAX_ARCHIVE_ENTRIES = 20000
_COMPILER_SUFFIXES = {'.pdt', '.pal', '.paw', '.pdn', '.psc', '.dll', '.exe', '.obj', '.lib',
                      '.pdb', '.idb', '.ilk', '.exp', '.ppo', '.rpt', '.lst', '.list', '.pin'}


class RoundtripConflict(ValueError):
    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__('回导冲突或依赖未解决：' + '；'.join(c['name'] + '：' + c['reason'] for c in conflicts[:8]))


@dataclass(frozen=True)
class ProgramPackage:
    files: dict
    program_path: str
    text: str
    target: dict | None = None
    ignored_files: tuple[str, ...] = ()


def _path(name):
    if not isinstance(name, str):
        raise ValueError('资源路径必须是文本')
    parts = name.replace('\\', '/').split('/')
    if not name or any(p in ('', '.', '..') for p in parts) or ':' in name or name.startswith('/'):
        raise ValueError('程序包包含不安全的路径：' + name)
    if any(p.endswith(('.', ' ')) or re.match(r'(?i)^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', p)
           or any(ord(c) < 32 or c in '<>"|?*' for c in p) for p in parts):
        raise ValueError('程序包包含 Windows 无效或保留路径：' + name)
    return '/'.join(parts)


def _text(raw):
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            return raw.decode(encoding).replace('\r\n', '\n').replace('\r', '')
        except UnicodeDecodeError:
            pass
    raise ValueError('程序和资源必须是 UTF-8 或 GBK 文本')


def _digest(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _package(files, target=None):
    if len(files) > MAX_FILES or sum(len(v) for v in files.values()) > MAX_BYTES:
        raise ValueError('程序包展开后过大')
    names = [n for n in files if n.lower().endswith('.pln')]
    if len(names) != 1:
        raise ValueError('每次请选择仅包含一个目标 PLN 的程序包')
    original = names[0]
    prefix = str(PurePosixPath(original).parent)
    prefix = '' if prefix == '.' else prefix + '/'
    selected = {}
    for name, data in files.items():
        if name.startswith(prefix):
            path = _path(name[len(prefix):])
            if path.casefold() in {n.casefold() for n in selected}:
                raise ValueError('程序包存在重名资源：' + path)
            selected[path] = data
    manifest = selected.get('.render-manifest.json')
    if manifest:
        try:
            target = json.loads(manifest)['target']
        except (KeyError, ValueError, TypeError) as error:
            raise ValueError('生成清单损坏') from error
    name = PurePosixPath(original).name
    text = _text(selected[name])
    functions(text)  # Reject malformed structure before storing a candidate.
    return ProgramPackage(selected, name, text, target)


def load_package(raw, name):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES:
        raise ValueError('请选择大小有效的程序文件')
    if name.lower().endswith('.pln'):
        return _package({_path(PurePosixPath(name.replace('\\', '/')).name): raw})
    if not name.lower().endswith('.zip'):
        raise ValueError('请选择原始或调试后的 ZIP / PLN 文件')
    files, ignored, seen = {}, [], set()
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > MAX_ARCHIVE_ENTRIES:
                raise ValueError('程序包文件过多')
            program_names = [PurePosixPath(e.filename.replace('\\', '/')).stem.casefold()
                             for e in archive.infolist() if e.filename.lower().endswith('.pln')]
            cache_folders = {'.' + value for value in program_names}
            expanded = 0
            for entry in archive.infolist():
                path = _path(entry.filename.rstrip('/'))
                if entry.is_dir():
                    continue
                if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('程序包不能包含符号链接')
                if path.casefold() in seen:
                    raise ValueError('程序包存在重复路径')
                seen.add(path.casefold())
                suffix = PurePosixPath(path).suffix.casefold()
                cache = any(part.casefold() in cache_folders for part in PurePosixPath(path).parts[:-1])
                basename = PurePosixPath(path).name.casefold()
                compiled = ((cache and not path.lower().endswith('.pln')) or suffix in _COMPILER_SUFFIXES
                            or re.fullmatch(r'\.[12](?:au|du|ec|hv|tb|ts|ul|uz|tm)', suffix)
                            or suffix in ('.lastsetup', '.dbgcfg') or basename == '.lastsetup'
                            or basename in ('seq_hash', 'stn_dec_compiler_hashshm', 'makefile')
                            or any(part.casefold() == 'lastsetup' for part in PurePosixPath(path).parts[:-1]))
                if compiled:
                    # Do not decompress or execute tester binaries/cache files.
                    ignored.append(path)
                    continue
                if len(files) >= MAX_FILES:
                    raise ValueError('程序包源码/资源文件过多')
                expanded += entry.file_size
                if expanded > MAX_BYTES or entry.file_size > MAX_BYTES:
                    raise ValueError('程序包展开后过大')
                if path.casefold() in {n.casefold() for n in files}:
                    raise ValueError('程序包存在重复路径')
                files[path] = archive.read(entry)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise ValueError('ZIP 损坏、加密或压缩方式不支持') from error
    return replace(_package(files), ignored_files=tuple(ignored))


def _binding(package):
    result = {n: _digest(_text(raw).encode()) for n, raw in package.files.items() if n.lower().endswith('.dec')}
    snapshot = package.files.get('roundtrip-context-binding.json') or package.files.get('roundtrip-baseline.json')
    if snapshot:
        configuration = json.loads(snapshot).get('configuration')
        if configuration:
            result['@configuration'] = _digest(configuration)
    return result


def _change(kind, name, before, after, status):
    params = parameter_changes(before, after) if before and after and kind in ('test', 'helper') else []
    return {'id': _digest([kind, name])[:24], 'kind': kind, 'name': name,
            'status': status, 'before': before, 'after': after,
            'diff': '\n'.join(difflib.unified_diff((before or '').splitlines(), (after or '').splitlines(),
                                                 fromfile='原始', tofile='调试后', lineterm='')),
            'parameterCandidates': params, 'canParameter': bool(params),
            'dependencies': [], 'affectedItems': []}


def analyze_packages(base, edited, target):
    if target.platform != 'chroma':
        raise ValueError('第一版回导仅支持 Chroma')
    expected = target.program_name + '.pln'
    if base.program_path != expected or edited.program_path != expected:
        raise ValueError('程序名与所选目标不一致；请先选择原 CP 和针卡目标')
    if base.target and base.target != asdict(target):
        raise ValueError('原始生成清单与所选 CP/平台/版本不一致')
    if edited.target and edited.target != asdict(target):
        raise ValueError('调试包的目标配置已改变，不能作为同一目标回导')
    manifest = base.files.get('.render-manifest.json')
    if manifest:
        try:
            for entry in json.loads(manifest)['artifacts']:
                name = _path(entry['path'])
                if name not in base.files or _digest(base.files[name]).casefold() != entry['sha256'].casefold():
                    raise ValueError('原始程序与生成清单不一致，请选择未修改的原始包：' + name)
        except (KeyError, TypeError) as error:
            raise ValueError('原始生成清单损坏') from error
    old_pins = {n: h for n, h in _binding(base).items() if not n.startswith('@')}
    new_pins = {n: h for n, h in _binding(edited).items() if not n.startswith('@')}
    pin_changed = old_pins != new_pins
    configuration_changed = ('@configuration' in _binding(base) and '@configuration' in _binding(edited)
                             and _binding(base)['@configuration'] != _binding(edited)['@configuration'])
    ignored_artifacts = [{'role': role, 'path': name, 'reason': '厂商编译产物/缓存，不作为回导源码且不执行'}
                         for role, package in (('baseline', base), ('edited', edited)) for name in package.ignored_files]
    inherited = base.files.get('roundtrip-profile.json')
    if inherited:
        previous = profile_from_json(inherited)
        if previous['target'] != asdict(target):
            raise ValueError('程序包携带的回导来源目标不匹配')
        if previous.get('scope') == 'incremental':
            from program_gen.core.debug_incremental import replay
            canonical = _package({n: base64.b64decode(b) for n,b in previous['baseFiles'].items()})
            expected_output = _package(replay(canonical,previous['changes']))
            from program_gen.core.debug_incremental import flow_rows
            if (normalized(outside_functions(expected_output.text))!=normalized(outside_functions(base.text))
                    or flow_rows(expected_output.text)[0]!=flow_rows(base.text)[0]
                    or {n:v for n,v in expected_output.files.items() if n.endswith(('.pat','.dec'))}!={n:v for n,v in base.files.items() if n.endswith(('.pat','.dec'))}):
                raise ValueError('原始包的全局/流程/资源与增量来源不一致')
            if normalized(flow_owned_body(expected_output.text)) != normalized(flow_owned_body(base.text)):
                # Initial numbers may be regenerated; compare each body instead.
                actual_functions=functions(base.text);expected_functions=functions(expected_output.text)
                if set(actual_functions)!=set(expected_functions) or any(normalized(flow_owned_body(v.source))!=normalized(flow_owned_body(actual_functions[n].source)) for n,v in expected_functions.items()):
                    raise ValueError('原始包与增量来源不一致')
            base=canonical
            inherited=None
        if previous.get('scope') == 'project':
            from program_gen.core.debug_project import verify_output
            verify_output(base, previous)
            inherited = None
            base = _package({n: base64.b64decode(b) for n, b in previous['baseFiles'].items()})
        existing = functions(base.text)
        for change in previous['changes'] if inherited else []:
            if change['kind'] in ('test', 'helper'):
                actual = existing[change['name']].source if change['name'] in existing else None
            elif change['kind'] == 'declaration':
                actual = declarations(base.text).get(change['name'])
            else:
                actual = _text(base.files[change['name']]) if change['name'] in base.files else None
            if normalized(actual or '') != normalized(change['after'] or ''):
                raise ValueError('原始包的回导来源记录与程序内容不一致：' + change['name'])
        base = _package({n: base64.b64decode(b) for n, b in previous['baseFiles'].items()})
    left, right = functions(base.text), functions(edited.text)
    tests = test_names(base.text) | test_names(edited.text)
    changes, unsupported = [], []
    if configuration_changed:
        unsupported.append({'name': '硬件配置来源记录', 'reason': '调试包的通信引脚/硬件布局记录改变，须在母本中维护；不会自动回导该记录'})
    for name in dict.fromkeys((*left, *right)):
        old, new = left.get(name), right.get(name)
        before, after = old.source if old else None, new.source if new else None
        if old and new and before == after:
            continue
        if name in tests and (not old or not new):
            unsupported.append({'name': name, 'reason': '新增/移除测试项须由 FLOW 管理，不能只导入一个函数体'})
            continue
        kind = 'test' if name in tests else 'helper'
        change = _change(kind, name, before, after, 'added' if not old else 'removed' if not new else 'modified')
        change['affectedItems'] = _affected(name, right, tests) if kind == 'helper' else [name]
        change['dependencies'] = sorted(_references(after or '')[0] | _references(after or '')[1])
        changes.append(change)
    old_declarations, new_declarations = declarations(base.text), declarations(edited.text)
    for name in old_declarations.keys() & new_declarations.keys():
        if normalized(old_declarations[name]) != normalized(new_declarations[name]):
            unsupported.append({'name': name, 'reason': '原有全局声明须在母本或对应配置维护：' + old_declarations[name] + ' → ' + new_declarations[name],
                                'before': old_declarations[name], 'after': new_declarations[name]})
    added = {name: source for name, source in new_declarations.items() if name not in old_declarations}
    for name, source in added.items():
        changes.append(_change('declaration', name, None, source, 'added'))
    old_outer, new_outer = outside_functions(base.text, left), outside_functions(edited.text, right)
    for source in added.values():
        new_outer = new_outer.replace(source, '', 1)
    if normalized(old_outer) != normalized(new_outer):
        unsupported.append({'name': '全局结构 / TEST_PRO / 原有声明',
                            'reason': '全局结构、调度、Bin 或原有全局声明改变，请在母本中维护；本次不能自动回写'})
    for path in sorted(set(base.files) | set(edited.files)):
        if path == expected or path.endswith('.json') or path.lower().endswith(('.txt', '.md')):
            continue
        before, after = base.files.get(path), edited.files.get(path)
        if before == after:
            continue
        if not path.lower().endswith('.pat'):
            reason = ('PIN DEC 发生修改或移动，须在母本中维护；不会自动替换针卡' if path.lower().endswith('.dec')
                      else '第一版仅导入 PAT 资源，其他工程资源需在对应配置中维护')
            unsupported.append({'name': path, 'reason': reason})
            continue
        changes.append(_change('resource', path, _text(before) if before is not None else None,
                               _text(after) if after is not None else None,
                               'added' if before is None else 'removed' if after is None else 'modified'))
    warnings = []
    if ignored_artifacts:
        warnings.append(f'已排除 {len(ignored_artifacts)} 个厂商编译产物/缓存；仅对比源程序与工程资源，不运行 DLL/EXE。')
    if pin_changed:
        warnings.append('调试包的 PIN DEC 与原始包不同：差异可查看，但针卡改动不会自动回导；依赖新增管脚/组的代码需先补齐母本。')
    if inherited:
        warnings.append('原始包已包含回导改动，旧改动与本次调试已合并列出；请明确选择需要继续保留的项目。')
    if not _binding(base):
        warnings.append('原始文件没有 PIN DEC，无法证明历史针卡来源；保存时将绑定当前目标，建议使用完整原始 ZIP。')
    evidence = [{n: _digest(raw) for n, raw in sorted(package.files.items())} for package in (base, edited)]
    return {'id': _digest([*evidence, asdict(target)])[:32], 'targetId': target.identity,
            'target': asdict(target), 'changes': changes, 'unsupported': unsupported, 'warnings': warnings,
            'ignoredArtifacts': ignored_artifacts,
            '_editedFiles': {n: base64.b64encode(b).decode() for n, b in edited.files.items()},
            '_baseFiles': {n: base64.b64encode(b).decode() for n, b in base.files.items()},
            '_binding': _binding(base)}


def compile_profile(analysis, selected, modes, name, acknowledge_omitted=False, *, scope='items', acknowledge_project=False):
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError('请填写不超过120字的回导名称')
    if scope == 'incremental':
        from program_gen.core.debug_incremental import compile_incremental
        return compile_incremental(analysis,name)
    if scope == 'project':
        from program_gen.core.debug_project import compile_project
        if not acknowledge_project:
            raise ValueError('请确认工程快照接管完整 PLN、流程与针卡，并锁定生成基线')
        return compile_project(analysis, name)
    if scope != 'items':
        raise ValueError('回导范围无效')
    known = {c['id']: c for c in analysis['changes']}
    if not isinstance(selected, list) or not selected or len(set(selected)) != len(selected) or any(i not in known for i in selected):
        raise ValueError('请至少选择一个有效改动')
    if (len(selected) != len(known) or analysis['unsupported']) and not acknowledge_omitted:
        raise ValueError('请确认未选择及不支持的改动不会被保存')
    changes = []
    for identity in selected:
        change = dict(known[identity])
        mode = modes.get(identity, 'custom')
        if mode not in ('custom', 'parameter') or (mode == 'parameter' and not change['canParameter']):
            raise ValueError('该改动不能唯一还原为参数配置')
        change['mode'] = mode
        changes.append(change)
    return {'schema': SCHEMA, 'name': name.strip(), 'target': analysis['target'], 'targetId': analysis['targetId'],
            'binding': analysis['_binding'], 'baseFiles': analysis['_baseFiles'], 'changes': changes,
            'resolutions': {}, 'omitted': [c['name'] for c in analysis['changes'] if c['id'] not in selected],
            'unsupported': analysis['unsupported'], 'validation': {'imported': True, 'compiled': False, 'hardware': False}}


def profile_from_json(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('回导 JSON 过大')
    try:
        data = json.loads(raw)
        if data.get('schema') == 'mcu.debug-incremental/1':
            from program_gen.core.debug_incremental import from_data
            return from_data(data)
        if data.get('schema') == 'mcu.debug-project/1':
            from program_gen.core.debug_project import project_from_data
            return project_from_data(data)
        if data.get('schema') != SCHEMA or not isinstance(data.get('changes'), list):
            raise ValueError('回导 JSON 版本或结构不支持')
        target = TargetKey(**data['target'])
        files = {_path(n): base64.b64decode(b, validate=True) for n, b in data['baseFiles'].items()}
        base = _package(files)
        changed_files = dict(files)
        text = base.text
        old_functions = functions(text)
        additions = []
        replacements = []
        for change in data['changes']:
            kind, name, before, after = (change[k] for k in ('kind', 'name', 'before', 'after'))
            if kind in ('test', 'helper'):
                old = old_functions.get(name)
                if (old.source if old else None) != before:
                    raise ValueError('回导基线函数内容不一致')
                if old:
                    replacements.append((old.start, old.end, after or ''))
                else:
                    additions.append(after or '')
            elif kind == 'declaration' and before is None:
                additions.append(after)
            elif kind == 'resource':
                _path(name)
                if not name.lower().endswith('.pat'):
                    raise ValueError('回导资源类型不支持')
                if (_text(files[name]) if name in files else None) != before:
                    raise ValueError('回导基线资源内容不一致')
                if after is None:
                    changed_files.pop(name, None)
                else:
                    changed_files[name] = after.encode('gbk')
            else:
                raise ValueError('回导修改类型不支持')
        for start, end, value in sorted(replacements, reverse=True):
            text = text[:start] + value + text[end:]
        text = '\n'.join(additions) + '\n' + text
        changed_files[base.program_path] = text.encode('gbk')
        analysis = analyze_packages(base, _package(changed_files), target)
        ids = [c['id'] for c in data['changes']]
        rebuilt = compile_profile(analysis, ids, {c['id']: c['mode'] for c in data['changes']}, data['name'], True)
        if rebuilt['binding'] != data['binding']:
            raise ValueError('回导针卡指纹不一致')
        # Omission records are audit information, never executable changes.
        omitted = data.get('omitted', [])
        unsupported = data.get('unsupported', [])
        if not isinstance(omitted, list) or not all(isinstance(v, str) for v in omitted):
            raise ValueError('回导遗漏记录无效')
        if not isinstance(unsupported, list) or not all(
                isinstance(v, dict) and isinstance(v.get('name'), str)
                and isinstance(v.get('reason'), str) for v in unsupported):
            raise ValueError('回导不支持项记录无效')
        rebuilt['omitted'] = list(dict.fromkeys(omitted + rebuilt['omitted']))
        rebuilt['unsupported'] = unsupported + [v for v in rebuilt['unsupported'] if v not in unsupported]
        # Imported JSON never inherits someone else's validation or decisions.
        return rebuilt
    except (KeyError, TypeError, AttributeError, UnicodeError, zipfile.BadZipFile) as error:
        raise ValueError('回导 JSON 内容无效') from error


def _affected(name, parsed, tests):
    graph = {key: {call for call, _ in calls(f.source)} - {key} for key, f in parsed.items()}
    def reaches(start, visited):
        if start == name:
            return True
        if start in visited:
            return False
        return any(reaches(child, visited | {start}) for child in graph.get(start, ()))
    return sorted(test for test in tests if reaches(test, set()))


def _references(source):
    helpers, patterns = set(), set()
    for name, spans in calls(source):
        if name in ('JUDGE_PAT', 'WRITE_PAT_MEM'):
            index = 0 if name == 'JUDGE_PAT' else 2
            if len(spans) > index:
                reference = source[slice(*spans[index])].strip().split(':')[0]
                if re.fullmatch(r'[A-Za-z_]\w*', reference):
                    patterns.add('pattern:' + reference)
        helpers.add(name)
    return helpers, patterns


def _conflict(identity, name, reason, base, custom, generated, *, resolvable=True):
    return {'id': identity, 'name': name, 'reason': reason, 'base': base or '', 'custom': custom or '',
            'generated': generated or '', 'fingerprint': _digest([identity, base, custom, generated]),
            'resolvable': resolvable}


def _choice(profile, conflict, conflicts):
    decision = profile.get('resolutions', {}).get(conflict['id'], {})
    if conflict['resolvable'] and decision.get('fingerprint') == conflict['fingerprint'] and decision.get('choice') in ('custom', 'generated'):
        return decision['choice']
    conflicts.append(conflict)
    return None


def _parameters(change, current, profile, conflicts):
    text = current
    base_calls, current_calls = list(calls(change['before'])), list(calls(current))
    for name in {p['call'] for p in change['parameterCandidates']}:
        if sum(n == name for n, _ in base_calls) != sum(n == name for n, _ in current_calls):
            conflicts.append(_conflict(change['id'], change['name'], '指令数量变化，参数位置不能唯一对应；请重新对比',
                                       change['before'], change['after'], current, resolvable=False))
            return current
    for ordinal, parameter in enumerate(change['parameterCandidates']):
        candidates = [(n, spans) for n, spans in calls(text) if n == parameter['call']]
        if parameter.get('operation') in ('wait-after','call-after'):
            spans = candidates[parameter['index']][1]
            end = spans[-1][1] + 1
            mask = structural_mask(text)
            while end < len(mask) and mask[end].isspace():
                end += 1
            if mask[end:end+1] != ';':
                conflicts.append(_conflict(change['id'], change['name'], '等待插入锚点已改变，请重新对比', '', '', current, resolvable=False))
                continue
            tail = mask[end+1:]
            if parameter.get('operation')=='call-after':
                desired=parameter['after'];instruction=desired.split('(',1)[0]
                following=re.match(r'\s*'+re.escape(instruction)+r'\s*\([^;]*\)\s*;',tail)
                if following:
                    if normalized(following[0])!=normalized(desired):
                        conflicts.append(_conflict(change['id']+':call:'+str(ordinal),change['name'],'同一位置新增不同仪器设置，请重新对比','',desired,following[0],resolvable=False))
                    continue
                text=text[:end+1]+'\n  '+desired+text[end+1:]
                continue
            following = re.match(r'\s*WAIT\s*\(\s*([^)]*)\)\s*;', tail)
            if following:
                if following[1].strip() != parameter['after']:
                    conflicts.append(_conflict(change['id'] + ':wait:' + str(ordinal), change['name'], '同一位置新增了不同等待，请重新对比', '', parameter['after'], following[1], resolvable=False))
                continue
            text = text[:end+1] + '\n  WAIT(' + parameter['after'] + ');' + text[end+1:]
            continue
        try:
            start, end = candidates[parameter['index']][1][parameter['argument']]
        except IndexError:
            conflicts.append(_conflict(change['id'], change['name'], '参数对应指令已移除', change['before'], change['after'], current, resolvable=False))
            continue
        found = text[start:end].strip()
        if found == parameter['after']:
            continue
        if found != parameter['before']:
            conflict = _conflict(change['id'] + ':' + str(ordinal), change['name'], '同一参数被双方修改',
                                 parameter['before'], parameter['after'], found)
            if _choice(profile, conflict, conflicts) != 'custom':
                continue
        text = text[:start] + parameter['after'] + text[end:]
    return text


def apply_profile(plan, profile):
    """Reconcile a compiled customization with one newly rendered target plan."""
    if profile.get('scope') == 'incremental':
        from program_gen.core.debug_incremental import apply_incremental
        return apply_incremental(plan,profile)
    if profile.get('scope') == 'project':
        from program_gen.core.debug_project import apply_project
        return apply_project(plan, profile)
    conflicts = []
    if asdict(plan.target) != profile['target']:
        conflict = _conflict('target', '目标配置', '产品/CP/平台/版本不匹配，请检查后明确选择是否复用',
                             json.dumps(profile['target']), '复用自定义配置', json.dumps(asdict(plan.target)),
                             resolvable=plan.target.platform == 'chroma')
        decision = _choice(profile, conflict, conflicts)
        if decision == 'generated':
            return plan
        if decision is None:
            raise RoundtripConflict(conflicts)
    files = {a.relative_path: a.content for a in plan.artifacts}
    current = _package(files)
    binding = _binding(current)
    expected_binding = profile['binding']
    pins_changed = {n: h for n, h in expected_binding.items() if not n.startswith('@')} != {n: h for n, h in binding.items() if not n.startswith('@')}
    context_changed = '@configuration' in expected_binding and expected_binding['@configuration'] != binding.get('@configuration')
    if expected_binding and (pins_changed or context_changed):
        conflict = _conflict('binding', '针卡与硬件配置', 'PIN DEC、通信引脚或存储布局已变化，请检查依赖后明确选择是否复用',
                             json.dumps(expected_binding), '复用自定义配置', json.dumps(binding))
        decision = _choice(profile, conflict, conflicts)
        if decision == 'generated':
            return plan
    source = current.text
    parsed = functions(source)
    replacements, additions, added_declarations, resource_updates = [], [], [], {}
    for change in profile['changes']:
        kind, name = change['kind'], change['name']
        base, custom = change['before'], change['after']
        if kind == 'resource':
            generated = _text(files[name]) if name in files else None
        elif kind == 'declaration':
            generated = declarations(source).get(name)
        else:
            generated = parsed[name].source if name in parsed else None
        canon = lambda t: normalized(flow_owned_body(t or '')) if kind == 'test' else normalized(t or '')
        if change['mode'] == 'parameter' and generated is not None:
            result = _parameters(change, generated, profile, conflicts)
        else:
            result = custom
            if canon(generated) != canon(base) and canon(generated) != canon(custom):
                conflict = _conflict(change['id'], name, '新生成内容与人工修改同时变化', base, custom, generated)
                if _choice(profile, conflict, conflicts) != 'custom':
                    continue
        if kind == 'resource':
            if result is not None and len(PurePosixPath(name).stem) > 32:
                conflicts.append(_conflict(change['id'], name, 'Pattern 名称超过32字符', base, custom, generated, resolvable=False))
            resource_updates[name] = result.encode('gbk') if result is not None else None
        elif kind == 'declaration':
            if generated is None:
                added_declarations.append(result or '')
            elif generated != result:
                start, end, _ = declaration_ranges(source)[name]
                replacements.append((start, end, result or ''))
        elif name in parsed:
            function = parsed[name]
            value = restore_test_number(result or '', generated) if kind == 'test' else result or ''
            replacements.append((function.start, function.end, value))
        elif result:
            additions.append(result)
    for start, end, value in sorted(replacements, reverse=True):
        source = source[:start] + value + source[end:]
    # Declarations/helpers precede all generated consumers, never TEST_PRO.
    first_function = min((f.start for f in functions(source).values()), default=0)
    if added_declarations or additions:
        source = source[:first_function] + '\n'.join((*added_declarations, *additions)) + '\n' + source[first_function:]
    updated_files = dict(files)
    for name, raw in resource_updates.items():
        if raw is None:
            updated_files.pop(name, None)
        else:
            updated_files[_path(name)] = raw
    updated_files[current.program_path] = source.encode('gbk')
    _check_dependencies(source, updated_files, profile, conflicts)
    if conflicts:
        raise RoundtripConflict(conflicts)
    # Carry a canonical pre-customization baseline so a second import compares
    # against generated code, retaining earlier debug changes instead of losing
    # them when a new Profile replaces the previous one.
    effective_analysis = analyze_packages(current, _package(updated_files), plan.target)
    if effective_analysis['unsupported']:
        # An explicitly resolved newly-added declaration may now collide with a
        # declaration introduced by the newer generator. Keep the older canonical
        # source as evidence rather than dropping that confirmed declaration.
        canonical = _package({n: base64.b64decode(b) for n, b in profile['baseFiles'].items()})
        if canonical.program_path == current.program_path and (not canonical.target or canonical.target == asdict(plan.target)):
            effective_analysis = analyze_packages(canonical, _package(updated_files), plan.target)
        else:
            raise RoundtripConflict([_conflict('baseline', '回导基线', '当前全局改动无法构造可重复回导的基线，请调整声明后重新导入', '', '', '', resolvable=False)])
    effective_profile = None
    if effective_analysis['changes']:
        modes = {c['id']: c['mode'] for c in profile['changes']}
        effective_profile = compile_profile(effective_analysis, [c['id'] for c in effective_analysis['changes']],
                                            {c['id']: modes.get(c['id'], 'custom') for c in effective_analysis['changes']},
                                            profile['name'], True)
    artifacts = []
    for artifact in plan.artifacts:
        if artifact.relative_path not in updated_files:
            continue
        content = updated_files.pop(artifact.relative_path)
        blockers = artifact.release_blockers
        if artifact.relative_path == current.program_path:
            blockers += ('ROUNDTRIP:UNVERIFIED:' + profile.get('id', profile['name']),)
        artifacts.append(replace(artifact, content=content, release_blockers=blockers))
    for name, content in updated_files.items():
        artifacts.append(ArtifactPlan(name, content, 'RESOURCE', ('roundtrip:' + profile['name'],)))
    receipt = {'schema': SCHEMA, 'profile': profile.get('id'), 'name': profile['name'], 'target': asdict(plan.target),
               'importedTarget': profile['target'],
               'changes': [{'name': c['name'], 'mode': c['mode'], 'kind': c['kind']} for c in profile['changes']],
               'validation': {'imported': True, 'compiled': False, 'hardware': False}}
    artifacts.append(ArtifactPlan('roundtrip-applied.json', json.dumps(receipt, ensure_ascii=False, indent=2).encode(),
                                  'METADATA', ('roundtrip',)))
    if effective_profile is not None:
        artifacts.append(ArtifactPlan('roundtrip-profile.json', json.dumps(effective_profile, ensure_ascii=False, indent=2).encode(),
                                      'METADATA', ('roundtrip',)))
    return RenderPlan.from_artifacts(plan.target, tuple(artifacts))


def _check_dependencies(source, files, profile, conflicts):
    base_files = {n: base64.b64decode(b) for n, b in profile['baseFiles'].items()}
    base = _package(base_files)
    known_calls = ({n for n, _ in calls(base.text)} - set(functions(base.text))) | set(PARAMETER_ARGUMENTS) | {
        'JUDGE_PAT', 'WRITE_PAT_MEM', 'SOCKET_INC', 'SOCKET_SET', 'TEST_NO', 'JUDGE_VARIABLE',
        'JUDGE_VARIABLE_MS', 'printf', 'sprintf', 'snprintf', 'fabs', 'abs', 'pow', 'memset', 'memcpy',
        'if', 'for', 'while', 'switch', 'sizeof', 'return',
        # Explicit Chroma interfaces: SDK plndlglib.h/stndpslib.h and the
        # machine-compiled 2026-10-27 PLN (FORCE_V_PPMU_X parser instruction).
        # Recognition is not a vendor syntax/arity or hardware verification.
        'GetPinChannel', 'GetPGChannel', 'RESULT_MLDPS_EX', 'FORCE_V_PPMU_X',
        'DEBUG_BREAK', *('TS'+str(i) for i in range(1,33)), 'WINDOW', 'RO',
        *('S'+str(i) for i in range(5)),
    }
    parsed = functions(source)
    known_calls |= set(parsed)
    known_words = set(re.findall(r'\b[A-Za-z_]\w*\b', structural_mask(base.text)))
    old_globals = {name for group in declarations(base.text) for name in group.split(',')}
    current_globals = {name for group in declarations(source) for name in group.split(',')}
    known_words -= old_globals - current_globals
    global_words = set(re.findall(r'\b[A-Za-z_]\w*\b', structural_mask(outside_functions(source))))
    for name, raw in files.items():
        if name.lower().endswith('.dec'):
            global_words.update(re.findall(r'\b[A-Za-z_]\w*\b', structural_mask(_text(raw))))
    changed_helpers = {c['name'] for c in profile['changes'] if c['kind'] == 'helper' and c['after']}
    arities = {}
    for name in changed_helpers & set(parsed):
        signature = next(((call, spans) for call, spans in calls(parsed[name].source) if call == name), None)
        if signature:
            arguments = [parsed[name].source[slice(*span)].strip() for span in signature[1]]
            arities[name] = 0 if arguments in ([''], ['void']) else len(arguments)
    for function_name, function in parsed.items():
        body = function.source
        helpers, patterns = _references(body)
        missing = sorted(helpers - known_calls)
        for pattern in patterns:
            name = pattern.split(':', 1)[1]
            matches = [p for p in files if p.lower().endswith('.pat') and PurePosixPath(p).stem == name]
            if not matches:
                missing.append(pattern)
            else:
                content = _text(files[matches[0]])
                exported = re.search(r'\bSPM_PATTERN\s*\(\s*([A-Za-z_]\w*)\s*\)\s*\{', structural_mask(content))
                if not exported or exported[1] != name:
                    missing.append(pattern + ':SPM_PATTERN名称不匹配')
        for call, spans in calls(body):
            if call in arities and spans[0][0] > structural_mask(body).find('{'):
                arguments = [body[slice(*span)].strip() for span in spans]
                count = 0 if arguments == [''] else len(arguments)
                if count != arities[call]:
                    missing.append('signature:' + call + '参数数量不匹配')
            if call not in ('JUDGE_PAT', 'WRITE_PAT_MEM'):
                continue
            argument = 1 if call == 'JUDGE_PAT' else 2
            if len(spans) <= argument:
                continue
            reference = body[slice(*spans[argument])].strip()
            match = re.match(r'([A-Za-z_]\w*):([A-Za-z_]\w*)', reference)
            if not match and call == 'JUDGE_PAT' and re.fullmatch(r'[A-Za-z_]\w*', reference):
                pattern = body[slice(*spans[0])].strip()
                if reference != '__' + pattern:
                    match = re.match(r'([A-Za-z_]\w*):([A-Za-z_]\w*)', pattern + ':' + reference)
            if match:
                pattern, label = match.groups()
                resource = next((raw for p, raw in files.items() if p.lower().endswith('.pat') and PurePosixPath(p).stem == pattern), None)
                if resource is None or not re.search(r'^\s*' + re.escape(label) + r'\s*:', structural_mask(_text(resource), strings=False), re.M):
                    missing.append('label:' + pattern + ':' + label)
        local = set(re.findall(r'\b(?:int|double|float|char|bool|VOLTAGE|CURRENT|TIME)\s+\**\s*([A-Za-z_]\w*)', body))
        for declaration in re.findall(r'\b(?:int|double|float|char|bool|VOLTAGE|CURRENT|TIME)\s+([^;{}]+);', structural_mask(body)):
            local.update(re.findall(r'(?:^|,)\s*\**\s*([A-Za-z_]\w*)', declaration))
        local |= set(re.findall(r'\b[A-Za-z_]\w*\b', body.split('{', 1)[0]))
        arrays = set(re.findall(r'\b([A-Za-z_]\w*)\s*\[', structural_mask(body)))
        missing += ['variable:' + n for n in sorted(arrays - known_words - global_words - local)]
        writes = set(re.findall(r'\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*(?:[+*/-]?=(?!=)|\+\+|--)', structural_mask(body)))
        missing += ['variable:' + n for n in sorted(writes - known_words - global_words - local)]
        words = set(re.findall(r'\b[A-Za-z_]\w*\b', structural_mask(body)))
        members = set(re.findall(r'(?:\.|->)\s*([A-Za-z_]\w*)', structural_mask(body)))
        pattern_words = {PurePosixPath(p).stem for p in files if p.lower().endswith('.pat')}
        labels = set()
        for _, spans in calls(body):
            for start, end in spans:
                label = re.search(r':\s*([A-Za-z_]\w*)', body[start:end])
                if label:
                    labels.add(label[1])
        language = {'int', 'double', 'float', 'char', 'bool', 'long', 'short', 'unsigned', 'signed', 'CURRENT',
                    'const', 'static', 'void', 'return', 'if', 'else', 'for', 'while', 'do', 'break',
                    'continue', 'switch', 'case', 'default', 'sizeof', 'true', 'false', 'NULL', 'SOCKET', 'TIME'}
        unknown = words - known_words - global_words - local - known_calls - helpers - members - pattern_words - labels - language
        # Auto labels belong to the selected Pattern, not a global variable.
        unknown = {n for n in unknown if not (n.startswith('__') and n[2:] in pattern_words)}
        missing += ['symbol:' + n for n in sorted(unknown)]
        if missing:
            conflicts.append(_conflict('dependencies:' + function_name, function_name, '依赖缺失或未识别的平台接口：' + ', '.join(sorted(set(missing))),
                                       '', body, '', resolvable=False))
    pin_words = set()
    for path, raw in files.items():
        if path.lower().endswith('.dec'):
            pin_words.update(re.findall(r'\b[A-Za-z_]\w*\b', _text(raw)))
    for change in profile['changes']:
        if change['kind'] != 'resource' or change['name'] not in files:
            continue
        content = _text(files[change['name']])
        header = re.search(r'\bHEADER\s+([^;]+);', structural_mask(content, strings=False))
        if header:
            pins = [v.strip() for v in header[1].split(',')]
            missing = [name for name in pins if name not in pin_words]
            widths = [len(v.replace(' ', '')) for v in re.findall(r'^\s*\*([^*\n]+)\*', structural_mask(content, strings=False), re.M)]
            if missing or any(width != len(pins) for width in widths):
                conflicts.append(_conflict('resource:' + change['name'], change['name'],
                                           'Pattern 管脚未在 PIN DEC 中定义或向量列数不符：' + ','.join(missing),
                                           '', content, '', resolvable=False))
