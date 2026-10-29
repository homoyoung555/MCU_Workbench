"""Public workspace flows preserve explicit activation and conflict decisions."""
import io
import json
from types import SimpleNamespace
import zipfile

import pytest

from gui.roundtrip_workspace import RoundtripWorkspace
from tests.test_debug_roundtrip import BASE, TARGET, package, plan


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    session = SimpleNamespace(
        editor=SimpleNamespace(name='mother.xlsx', ensure_source_current=lambda: None),
        loaded_compilation=(object(), object()),
        targets=[{'id': TARGET.identity, 'platform': TARGET.platform, 'cp': TARGET.cp,
                  'variant': TARGET.variant, 'name': TARGET.program_name}],
        checked={'previous': True},
    )
    generated = SimpleNamespace(plan=plan())
    monkeypatch.setattr('gui.generation.preview_plan', lambda *args, **kwargs: generated.plan)
    return RoundtripWorkspace(session, tmp_path / 'roundtrip'), generated


def zip_bytes(text):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, content in package(text).files.items():
            archive.writestr(name, content)
    return stream.getvalue()


def test_project_snapshot_explicit_scope_export_restart_and_baseline_gate(workspace):
    ws, generated = workspace
    analysis = analyze(ws, BASE.replace('#C(1,2)', '#C(9,10)').replace('16,AVE', '8,AVE'))
    payload = {'analysisId': analysis['id'], 'name': 'Project', 'scope': 'project'}
    with pytest.raises(ValueError, match='确认'):
        ws.save(payload)
    state = ws.save({**payload, 'acknowledgeProject': True})
    item = state['profiles'][0]
    assert item['scope'] == 'project' and item['coverage'] and not item['enabled']
    identity = item['id']
    ws.activate({'profileId': identity})
    assert ws.preview({'targetId': TARGET.identity})['lastPreview']['applied']
    restarted = RoundtripWorkspace(ws.session, ws.root)
    assert restarted.active_profile()['scope'] == 'project'
    restored = restarted.upload(restarted.export(identity), 'project.json', 'profile')
    assert restored['profiles'][-1]['scope'] == 'project'
    generated.plan = plan(BASE.replace('WAIT(1mS)', 'WAIT(3mS)'))
    preview = restarted.preview({'targetId': TARGET.identity})['lastPreview']
    assert preview['conflicts'] and not preview['conflicts'][0]['resolvable']


def test_incremental_workspace_requires_review_and_survives_restart(workspace):
    ws,_=workspace
    analysis=analyze(ws,BASE.replace('16,AVE','8,AVE'))
    assert analysis['incrementalChanges'] and analysis['incrementalError'] is None
    payload={'analysisId':analysis['id'],'name':'Formal input','scope':'incremental'}
    with pytest.raises(ValueError,match='审核'):ws.save(payload)
    state=ws.save({**payload,'acknowledgeIncremental':True})
    identity=state['profiles'][-1]['id']
    ws.activate({'profileId':identity})
    restarted=RoundtripWorkspace(ws.session,ws.root)
    assert restarted.active_profile()['scope']=='incremental'
    assert restarted.preview({'targetId':TARGET.identity})['lastPreview']['applied']


def analyze(workspace, edited):
    workspace.upload(zip_bytes(BASE), 'original.zip', 'baseline')
    workspace.upload(zip_bytes(edited), 'debug.zip', 'edited')
    return workspace.analyze({'targetId': TARGET.identity})['analysis']


def save(workspace, edited=None, **overrides):
    analysis = analyze(workspace, edited or BASE.replace('16,AVE', '8,AVE'))
    payload = {'analysisId': analysis['id'], 'selected': [c['id'] for c in analysis['changes']],
               'modes': {}, 'name': 'Bench debug'}
    payload.update(overrides)
    state = workspace.save(payload)
    return state['profiles'][-1]['id']


def test_upload_analyze_save_requires_separate_activation(workspace):
    ws, _ = workspace
    identity = save(ws)
    state = ws.state()
    assert state['uploads']['baseline']['sha256'] != state['uploads']['edited']['sha256']
    assert not any(k.startswith('_') for k in state['analysis'])
    assert state['profiles'][0]['changeCount'] == 1
    assert state['activeProfileId'] is None and ws.active_profile() is None
    assert (ws.root / (identity + '.json')).exists()
    preview = ws.preview({'targetId': TARGET.identity})['lastPreview']
    assert not preview['applied'] and preview['warnings']


def test_activation_and_deactivation_survive_workspace_restart(workspace):
    ws, _ = workspace
    identity = save(ws)
    ws.activate({'profileId': identity})
    assert ws.session.checked is None
    restored = RoundtripWorkspace(ws.session, ws.root)
    assert restored.active_profile()['id'] == identity
    # Returning a profile must not permit callers to mutate the stored authority.
    external = restored.active_profile()
    external['name'] = 'modified copy'
    assert restored.active_profile()['name'] == 'Bench debug'
    assert restored.preview({'targetId': TARGET.identity})['lastPreview']['applied']
    restored.activate({'profileId': None})
    assert RoundtripWorkspace(ws.session, ws.root).active_profile() is None


def test_profile_json_reimport_resets_validation_and_decisions_without_activation(workspace):
    ws, _ = workspace
    identity = save(ws)
    data = json.loads(ws.export(identity))
    data['validation'] = {'imported': True, 'compiled': True, 'hardware': True}
    data['resolutions'] = {'forged': {'choice': 'custom', 'fingerprint': 'claimed'}}
    state = ws.upload(json.dumps(data).encode(), 'external.json', 'profile')
    imported = json.loads(ws.export(state['profiles'][-1]['id']))
    assert imported['id'] != identity
    assert imported['validation'] == {'imported': True, 'compiled': False, 'hardware': False}
    assert imported['resolutions'] == {}
    assert ws.active_profile() is None


def test_new_upload_invalidates_previous_analysis_id(workspace):
    ws, _ = workspace
    old = analyze(ws, BASE.replace('16,AVE', '8,AVE'))
    ws.upload(zip_bytes(BASE.replace('16,AVE', '4,AVE')), 'new-debug.zip', 'edited')
    with pytest.raises(ValueError, match='过期'):
        ws.save({'analysisId': old['id'], 'selected': [c['id'] for c in old['changes']], 'name': 'stale'})
    assert not ws.state()['profiles']


def test_omitted_changes_require_explicit_acknowledgement(workspace):
    ws, _ = workspace
    analysis = analyze(ws, BASE.replace('16,AVE', '8,AVE').replace('WAIT(2mS)', 'WAIT(5mS)'))
    payload = {'analysisId': analysis['id'], 'selected': [analysis['changes'][0]['id']], 'name': 'Partial'}
    with pytest.raises(ValueError, match='确认'):
        ws.save(payload)
    state = ws.save({**payload, 'acknowledgeOmitted': True})
    stored = json.loads(ws.export(state['profiles'][0]['id']))
    assert len(stored['changes']) == 1 and len(stored['omitted']) == 1


def test_preview_resolution_is_bound_to_generated_content_and_persists(workspace):
    ws, generated = workspace
    identity = save(ws, BASE.replace('WAIT(2mS)', 'WAIT(5mS)'))
    ws.activate({'profileId': identity})
    generated.plan = plan(BASE.replace('WAIT(2mS)', 'WAIT(6mS)'))
    conflict = ws.preview({'targetId': TARGET.identity})['lastPreview']['conflicts'][0]
    result = ws.resolve({'profileId': identity, 'conflictId': conflict['id'], 'choice': 'custom'})
    assert result['lastPreview']['applied'] and not result['lastPreview']['conflicts']
    restored = RoundtripWorkspace(ws.session, ws.root)
    assert not restored.preview({'targetId': TARGET.identity})['lastPreview']['conflicts']
    generated.plan = plan(BASE.replace('WAIT(2mS)', 'WAIT(7mS)'))
    renewed = restored.preview({'targetId': TARGET.identity})['lastPreview']['conflicts'][0]
    assert renewed['fingerprint'] != conflict['fingerprint']


def test_missing_dependencies_cannot_be_overridden(workspace):
    ws, _ = workspace
    identity = save(ws, BASE.replace('POWER_ON(3.3V);', 'POWER_ON(3.3V); missing_helper();'))
    ws.activate({'profileId': identity})
    conflict = ws.preview({'targetId': TARGET.identity})['lastPreview']['conflicts'][0]
    assert not conflict['resolvable']
    for choice in ('custom', 'generated'):
        with pytest.raises(ValueError, match='不能直接选择覆盖'):
            ws.resolve({'profileId': identity, 'conflictId': conflict['id'], 'choice': choice})
    assert ws.active_profile()['resolutions'] == {}


@pytest.mark.parametrize('tamper', ['schema', 'function', 'path', 'changes'])
def test_tampered_profile_json_is_rejected_without_saving(workspace, tamper):
    ws, _ = workspace
    identity = save(ws)
    data = json.loads(ws.export(identity))
    if tamper == 'schema':
        data['schema'] = 'untrusted/99'
    elif tamper == 'function':
        data['changes'][0]['before'] = 'forged original'
    elif tamper == 'path':
        data['baseFiles']['../escape.pat'] = 'eA=='
    else:
        data['changes'] = {}
    with pytest.raises(ValueError):
        ws.upload(json.dumps(data).encode(), 'tampered.json', 'profile')
    assert [p['id'] for p in ws.state()['profiles']] == [identity]
    assert len(list(ws.root.glob('*.json'))) == 1


@pytest.mark.parametrize('damage', ['missing', 'corrupt'])
def test_missing_or_corrupt_active_profile_does_not_silently_use_mother(workspace, damage):
    ws, _ = workspace
    identity = save(ws)
    ws.activate({'profileId': identity})
    path = ws.root / (identity + '.json')
    if damage == 'missing':
        path.unlink()
    else:
        path.write_text('{broken JSON', encoding='utf-8')
    restored = RoundtripWorkspace(ws.session, ws.root)
    with pytest.raises(ValueError, match='丢失或损坏'):
        restored.active_profile()
    with pytest.raises(ValueError, match='丢失或损坏'):
        restored.preview({'targetId': TARGET.identity})
    restored.activate({'profileId': None})
    assert restored.active_profile() is None
