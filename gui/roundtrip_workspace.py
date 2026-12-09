"""Persistent user-confirmed debug customizations, separate from workbook data."""
from copy import deepcopy
from pathlib import Path
import json
import re
import secrets

from program_gen.core.debug_roundtrip import (
    RoundtripConflict, analyze_packages, apply_profile, compile_profile, load_package,
    profile_from_json,
)
from program_gen.render_plan import TargetKey


class RoundtripWorkspace:
    def __init__(self, session, root):
        self.session, self.root = session, Path(root)
        self.uploads, self.analysis, self.last_preview = {}, None, None
        self.profiles, self.active_id = {}, None
        self.last_writeback,self._writeback_plan=None,None
        for path in sorted(self.root.glob('*.json')):
            if not re.fullmatch(r'[0-9a-f]{24}', path.stem):
                continue
            # Corrupt active profiles must not silently disappear at generation.
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                restored = profile_from_json(json.dumps(data).encode())
                restored.update(id=path.stem, resolutions=data.get('resolutions', {}))
                self.profiles[path.stem] = restored
            except (ValueError, TypeError, OSError):
                continue
        active = self.root / 'active.json'
        if active.exists():
            try:
                self.active_id = json.loads(active.read_text(encoding='utf-8'))['profileId']
            except (ValueError, KeyError):
                raise ValueError('回导启用记录损坏，请恢复 active.json 后重试')

    def _write(self, path, data):
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(path)

    def active_profile(self):
        if self.active_id is None:
            return None
        if self.active_id not in self.profiles:
            raise ValueError('已启用的回导配置丢失或损坏，请在调试回导页面停用或重新导入')
        return deepcopy(self.profiles[self.active_id])

    def state(self):
        loaded = self.session.editor is not None
        targets = [{**t, 'program_name': t.get('name')} for t in self.session.targets if t['platform'] == 'chroma'] if loaded else []
        analysis = {k: deepcopy(v) for k, v in self.analysis.items() if not k.startswith('_')} if self.analysis else None
        profiles = [{'id': p['id'], 'name': p['name'], 'targetId': p['targetId'],
                     'enabled': p['id'] == self.active_id, 'changeCount': len(p['changes']),
                     'scope': p.get('scope', 'items'), 'coverage': p.get('coverage'),
                     'omitted': p.get('omitted', []), 'unsupported': p.get('unsupported', []),
                     'validation': p['validation']} for p in self.profiles.values()]
        return {'loaded': loaded, 'name': self.session.editor.name if loaded else '', 'targets': targets,
                'uploads': {role: ({'name': record['name'], 'sha256': record['sha256']} if record else None)
                            for role, record in ((r, self.uploads.get(r)) for r in ('baseline', 'edited'))},
                'analysis': analysis, 'profiles': profiles, 'activeProfileId': self.active_id,
                'lastPreview': deepcopy(self.last_preview),'lastWriteback':deepcopy(self.last_writeback)}

    def upload(self, raw, name, role):
        from hashlib import sha256
        if role == 'profile':
            profile = profile_from_json(raw)
            profile['id'] = secrets.token_hex(12)
            self.profiles[profile['id']] = profile
            self._write(self.root / (profile['id'] + '.json'), profile)
        elif role in ('baseline', 'edited'):
            package = load_package(raw, name)
            self.uploads[role] = {'name': name, 'sha256': sha256(raw).hexdigest(), 'package': package}
            self.analysis = None
        else:
            raise ValueError('上传用途无效')
        self.last_preview = None
        return self.state()

    def _current(self, target_id):
        if self.session.editor is None:
            raise ValueError('请先在程序页面载入母本')
        self.session.editor.ensure_source_current()
        choices = {t['id']: t for t in self.session.targets}
        if target_id not in choices or choices[target_id]['platform'] != 'chroma':
            raise ValueError('请选择有效的 Chroma 目标')
        choice = choices[target_id]
        target = TargetKey(choice['platform'], choice['cp'], choice['variant'], choice['name'])
        # Deliberately use the loaded original, not an unsaved draft from another
        # browser tab. Reusing the loaded compilation never recompiles the XLSX.
        cached = getattr(self.session, 'loaded_compilation', None)
        if cached is None:
            raise ValueError('载入时的编译计划不可用，请重新载入母本')
        return target, cached

    def analyze(self, payload):
        target, _ = self._current(payload.get('targetId'))
        if not all(role in self.uploads for role in ('baseline', 'edited')):
            raise ValueError('请先上传原始和调试后的程序')
        self.analysis = analyze_packages(self.uploads['baseline']['package'], self.uploads['edited']['package'], target)
        try:
            from program_gen.core.debug_incremental import compile_incremental
            candidate=compile_incremental(self.analysis,'增量预览')
            self.analysis['incrementalChanges']=[{k:(v[:12000]+'\n…（完整内容保存在Profile）' if isinstance(v,str) and len(v)>12000 else v)
                                                 for k,v in c.items() if k in ('id','kind','name','mode','before','after','diff','parameterCandidates')}
                                                for c in candidate['changes']]
            self.analysis['incrementalError']=None
        except ValueError as error:
            self.analysis['incrementalChanges']=[]
            self.analysis['incrementalError']=str(error)
        self.last_preview = None
        return self.state()

    def save(self, payload):
        if not self.analysis or payload.get('analysisId') != self.analysis['id']:
            raise ValueError('对比结果已过期，请重新对比')
        self._current(self.analysis['targetId'])
        if payload.get('scope')=='incremental' and payload.get('acknowledgeIncremental') is not True:
            raise ValueError('请确认审核全部增量输入操作（含全局、流程、针卡及新增测试项）')
        profile = compile_profile(self.analysis, payload.get('selected'), payload.get('modes', {}),
                                  payload.get('name'), payload.get('acknowledgeOmitted') is True,
                                  scope=payload.get('scope', 'items'), acknowledge_project=payload.get('acknowledgeProject') is True)
        # Standalone PLN imports bind to the current pin map after explicit save.
        if not profile['binding'] or '@configuration' not in profile['binding']:
            from gui.generation import preview_plan
            from program_gen.core.debug_roundtrip import _binding, _package
            _, (workbook, compilation) = self._current(profile['targetId'])
            normal = preview_plan(workbook, compilation, profile['targetId'])
            current_binding = _binding(_package({a.relative_path: a.content for a in normal.artifacts}))
            import base64
            if '@configuration' in current_binding:
                snapshot = json.loads(normal.artifact('roundtrip-baseline.json').content)
                raw = json.dumps({'configuration': snapshot['configuration']}, ensure_ascii=False).encode()
                profile['baseFiles']['roundtrip-context-binding.json'] = base64.b64encode(raw).decode()
                profile['binding']['@configuration'] = current_binding['@configuration']
            for a in normal.artifacts:
                if a.relative_path.lower().endswith('.dec') and a.relative_path not in profile['baseFiles']:
                    profile['baseFiles'][a.relative_path] = base64.b64encode(a.content).decode()
                    profile['binding'][a.relative_path] = current_binding[a.relative_path]
        profile['id'] = secrets.token_hex(12)
        self._write(self.root / (profile['id'] + '.json'), profile)
        self.profiles[profile['id']] = profile
        self.last_preview = None
        return self.state()

    def activate(self, payload):
        identity = payload.get('profileId')
        if identity is not None and identity not in self.profiles:
            raise ValueError('回导配置不存在')
        if identity is not None:
            from gui.roundtrip_writeback import validate_writeback_guards
            validate_writeback_guards(self.session.editor,self.profiles[identity])
        self.active_id = identity
        self._write(self.root / 'active.json', {'profileId': identity})
        self.session.checked = None
        self.last_preview = None
        return self.state()

    def preview(self, payload):
        from gui.generation import preview_plan
        target, (workbook, compilation) = self._current(payload.get('targetId'))
        normal = preview_plan(workbook, compilation, target.identity)
        active = self.active_profile()
        self.last_preview = {'targetId': target.identity, 'conflicts': [], 'warnings': [], 'applied': False}
        if active is None:
            self.last_preview['warnings'].append('未启用回导配置，后续按母本生成')
        else:
            try:
                from gui.roundtrip_writeback import validate_writeback_guards
                validate_writeback_guards(self.session.editor,active)
                applied = apply_profile(normal, active)
                self.last_preview.update(applied=applied.identity != normal.identity,
                                         warnings=[('工程快照接管完整 PLN/PAT/DEC（含流程、全局配置、针卡）；基线已核对。'
                                                    if active.get('scope') == 'project' else '单项回导完整性检查通过。')
                                                   + '尚未进行机台编译或上机验证。'])
            except RoundtripConflict as error:
                self.last_preview['conflicts'] = error.conflicts
        return self.state()

    def resolve(self, payload):
        identity, conflict_id, choice = (payload.get(k) for k in ('profileId', 'conflictId', 'choice'))
        if identity != self.active_id or identity not in self.profiles or choice not in ('custom', 'generated'):
            raise ValueError('请选择当前启用配置的有效冲突处理方式')
        conflicts = (self.last_preview or {}).get('conflicts', [])
        conflict = next((c for c in conflicts if c['id'] == conflict_id), None)
        if conflict is None or not conflict.get('resolvable'):
            raise ValueError('该冲突需补齐依赖或重新导入，不能直接选择覆盖')
        profile = self.profiles[identity]
        profile['resolutions'][conflict_id] = {'choice': choice, 'fingerprint': conflict['fingerprint']}
        profile['validation'] = {'imported': True, 'compiled': False, 'hardware': False}
        self._write(self.root / (identity + '.json'), profile)
        self.session.checked = None
        return self.preview({'targetId': self.last_preview['targetId']})

    def export(self, identity):
        if identity not in self.profiles:
            raise ValueError('回导配置不存在')
        return json.dumps(self.profiles[identity], ensure_ascii=False, indent=2).encode('utf-8')

    def writeback_prepare(self,payload):
        from gui.roundtrip_writeback import prepare_writeback
        from program_gen.core.debug_roundtrip import _digest
        profile=self.active_profile()
        if profile is None:raise ValueError('请先启用需要回写的增量配置')
        self._current(profile['targetId'])
        proposal=prepare_writeback(self.session.editor,profile)
        identity=_digest([self.session.editor.sha256,profile,proposal])[:24]
        self._writeback_plan={'id':identity,'profile':profile,'proposal':proposal}
        self.last_writeback={'status':'prepared','planId':identity,**proposal}
        return self.state()

    def writeback_apply(self,payload):
        if payload.get('confirm') is not True:raise ValueError('请确认回写清单后另存母本副本')
        stored=self._writeback_plan
        if stored is None or payload.get('planId')!=stored['id']:raise ValueError('回写计划过期，请重新预览')
        self._current(stored['profile']['targetId'])
        from program_gen.core.debug_roundtrip import _digest
        if _digest(self.active_profile())!=_digest(stored['profile']):raise ValueError('启用配置已改变，请重新预览回写')
        from gui.roundtrip_writeback import build_writeback
        folder=self.root/'writebacks'/stored['id']
        if folder.exists():raise ValueError('该回写计划已保存，请使用已保存的副本')
        path=folder/(Path(self.session.editor.name).stem+'_回写副本.xlsx')
        result=build_writeback(self.session.editor,stored['profile'],stored['proposal'],path)
        folder.mkdir(parents=True,exist_ok=False)
        path.write_bytes(result['raw'])
        residual=result['remainingProfile'];residual_path=None
        if residual is not None:
            residual['id']=secrets.token_hex(12)
            self._write(self.root/(residual['id']+'.json'),residual)
            self.profiles[residual['id']]=residual
            residual_path=folder/'剩余增量配置.json';self._write(residual_path,residual)
        report={'workbookPath':str(path.resolve()),'remainingProfilePath':str(residual_path.resolve()) if residual_path else None,
                'remainingProfileId':residual['id'] if residual else None,'consumedItems':result['consumedItems'],
                  'projectedItems':result['projectedItems'],'dependentInitializations':result.get('dependentInitializations',[]),
                  'changes':stored['proposal']['changes'],'patternLinks':result.get('patternLinks',[]),'unresolved':stored['proposal']['unresolved'],
                'originalUnmodified':True,'plainWorkbookGenerationCompared':True,
                'deliveryChecks':result.get('deliveryChecks',{}),
                'note':'请先载入回写副本，再启用剩余配置；已回写操作已移除。'}
        self._write(folder/'回写报告.json',report)
        self.last_writeback={'status':'saved','planId':stored['id'],**report}
        return self.state()
