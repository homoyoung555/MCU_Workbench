"""Same-origin HTTP surface for the isolated roundtrip workspace."""
import json
from types import SimpleNamespace
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from gui.server import Session, make_server
from tests.test_debug_roundtrip import BASE, TARGET, package, plan


def test_authenticated_import_save_activate_preview_and_export(tmp_path):
    session = Session(master=None, output=tmp_path / 'runs')
    session.editor = SimpleNamespace(name='master.xlsx', ensure_source_current=lambda: None)
    session.targets = [{'id': TARGET.identity, 'platform': 'chroma', 'cp': 'CP1',
                        'variant': 'production', 'name': TARGET.program_name}]
    session.loaded_compilation = (object(), object())
    with patch('gui.server.WORKSPACE', tmp_path / 'workspace'):
        http = make_server(0, empty=True, session=session)
    threading.Thread(target=http.serve_forever, daemon=True).start()

    def request(path, payload=None, *, raw=None, role=None, valid_token=True):
        headers = {'Origin': http.origin, 'X-GUI-Session': http.token if valid_token else 'wrong'}
        if raw is not None:
            headers.update({'Content-Type': 'application/octet-stream', 'X-Role': role, 'X-File-Name': TARGET.program_name + '.pln'})
            data = raw
        elif payload is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(payload).encode()
        else:
            data = None
        with urlopen(Request(http.origin + path, headers=headers, data=data), timeout=10) as response:
            result = response.read()
            return json.loads(result) if response.headers['Content-Type'].startswith('application/json') else result

    try:
        html = request('/roundtrip')
        assert b'id="connection"' in html and b'/roundtrip.js' in html
        assert b'activeProfileId' in request('/roundtrip.js')
        try:
            request('/api/roundtrip/state', valid_token=False)
            raise AssertionError('missing auth gate')
        except HTTPError as error:
            assert error.code == 403
        request('/api/roundtrip/upload', raw=BASE.encode(), role='baseline')
        request('/api/roundtrip/upload', raw=BASE.replace('16,AVE', '8,AVE').encode(), role='edited')
        analysis = request('/api/roundtrip/analyze', {'targetId': TARGET.identity})['analysis']
        change = analysis['changes'][0]
        with patch('gui.generation.preview_plan', return_value=plan()):
            saved = request('/api/roundtrip/save', {'analysisId': analysis['id'], 'name': 'HTTP debug',
                                                   'selected': [change['id']], 'modes': {change['id']: 'parameter'}})
        assert saved['activeProfileId'] is None
        identity = saved['profiles'][0]['id']
        request('/api/roundtrip/activate', {'profileId': identity})
        with patch('gui.generation.preview_plan', return_value=plan()):
            preview = request('/api/roundtrip/preview', {'targetId': TARGET.identity})
        assert preview['lastPreview']['applied']
        exported = request('/api/roundtrip/export?id=' + identity)
        assert exported['validation'] == {'imported': True, 'compiled': False, 'hardware': False}
        assert request('/api/roundtrip/activate', {'profileId': None})['activeProfileId'] is None
    finally:
        http.shutdown()
        http.server_close()
