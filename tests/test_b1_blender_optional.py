"""Real-process tests for the first B1 slice; no models or Blender are launched."""
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ('agent.py', 'project_policy.py', 'runtime_paths.py', 'workspace_ops.py', 'workspace_metrics.py',
         'arena_security.py', 'web_app.py', 'pick_model.py', 'desktop_modules.py', 'arena_ledger.py')


class OptionalBlenderProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='ai-b1-')
        self.root = Path(self.tmp.name)
        for name in FILES:
            shutil.copy2(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'agent_modules', self.root / 'agent_modules',
                        ignore=shutil.ignore_patterns('__pycache__'))
        (self.root / 'tools').mkdir()
        for package in (ROOT / 'tools').iterdir():
            if package.is_dir() and package.name != 'blender':
                shutil.copytree(package, self.root / 'tools' / package.name,
                                ignore=shutil.ignore_patterns('__pycache__', 'tests'))
        for folder in ('frontend', 'backend'):
            shutil.copytree(ROOT / 'windows_app' / folder, self.root / 'windows_app' / folder,
                            ignore=shutil.ignore_patterns('__pycache__'))
        # Do not inherit user configuration, model URLs, proxies or credentials.
        self.env = {k: v for k, v in os.environ.items() if k.upper() in
                    {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'HOME', 'USERPROFILE'}}
        self.env.update({'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8',
                         'AI_WORK_MODE': 'blender', 'AI_DESKTOP_B1': '1', 'AI_WEB_NO_BROWSER': '1',
                         'AI_WEB_PORT': '0', 'AI_WEB_EXACT_PORT': '1', 'AI_RESOURCE_MONITOR': '0',
                         'AI_DATA_DIR': str(self.root / 'data'),
                         'AGENT_WORKSPACE_DIR': str(self.root / 'workspace'),
                         'AI_CHAT_DIR': str(self.root / 'chats'),
                         'LLM_BASE_URL': 'http://127.0.0.1:1/v1',
                         'NO_PROXY': '*', 'no_proxy': '*'})

    def tearDown(self):
        self.tmp.cleanup()

    def run_python(self, code):
        return subprocess.run([sys.executable, '-c', code], cwd=self.root, env=self.env,
                              text=True, encoding='utf-8', capture_output=True, timeout=20)

    def install_blender_package(self):
        shutil.copytree(ROOT / 'tools' / 'blender', self.root / 'tools' / 'blender',
                        ignore=shutil.ignore_patterns('__pycache__', 'tests'))
        for name in ('blender_tools.py', 'blender_render.py', 'blender_inspect.py'):
            shutil.copy2(ROOT / name, self.root / name)

    def test_core_without_blender_rejects_stale_tool_and_hides_context(self):
        result = self.run_python('''
import json, sys, agent
names = [s['function']['name'] for s in agent._tools_schema_for_mode()]
assert 'blender_tools' not in sys.modules
assert 'blender' not in names
assert 'Режим Blender: инструмент blender' not in agent.system_prompt_for_workspace()
answer = agent.run_tool({'name': 'blender', 'args': {'action':'versions'}}, False)
assert 'Неизвестный инструмент' in answer, answer
assert 'blender_tools' not in sys.modules
print('OK')
''')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn('OK', result.stdout)

    def test_blender_is_not_imported_until_used(self):
        self.install_blender_package()
        result = self.run_python('''
import sys, agent
assert 'blender_tools' not in sys.modules
assert 'blender' in [x['function']['name'] for x in agent._tools_schema_for_mode()]
assert 'blender_tools' not in sys.modules
module = agent._load_blender_component()
assert module is sys.modules['blender_tools']
print('OK')
''')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_disabled_mode_does_not_import_and_refuses_execution(self):
        self.install_blender_package()
        self.env['AI_WORK_MODE'] = 'chat'
        result = self.run_python("""
import sys, agent
assert 'blender' not in [s['function']['name'] for s in agent._tools_schema_for_mode()]
answer = agent.run_tool({'name':'blender','args':{'action':'versions'}}, False)
assert 'только в режиме Blender' in answer, answer
assert 'blender_tools' not in sys.modules
""")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_fake_local_provider_answers_without_blender(self):
        calls = []
        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                body = json.dumps({'choices':[{'message': {'content':'Синтетический ответ'}, 'finish_reason':'stop'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            result = self.run_python(f"""
import agent, sys
answer = agent._call_model_plain('http://127.0.0.1:{port}/v1', 'fake', [{{'role':'user','content':'test'}}], timeout=3)
assert answer == 'Синтетический ответ', answer
assert 'blender_tools' not in sys.modules
""")
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(len(calls), 1)
            self.assertNotIn('blender', [x['function']['name'] for x in calls[0].get('tools', [])])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_context_diagnostic_and_no_loading_for_availability(self):
        probe = "import agent,sys; print(len(agent.system_prompt_for_workspace().encode('utf-8'))); assert 'blender_tools' not in sys.modules"
        missing = self.run_python(probe)
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.install_blender_package()
        installed = self.run_python(probe)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertGreater(int(installed.stdout.strip()), int(missing.stdout.strip()))

    def test_absent_component_cannot_be_loaded_from_workspace(self):
        untrusted = self.root / 'untrusted'
        untrusted.mkdir()
        (untrusted / 'blender_tools.py').write_text("raise RuntimeError('untrusted module executed')\n", encoding='utf-8')
        result = self.run_python(f"""
import sys, agent
sys.path.insert(0, {str(untrusted)!r})
assert agent._load_blender_component() is None
assert 'blender_tools' not in sys.modules
""")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_missing_transitive_dependency_is_not_misreported(self):
        self.install_blender_package()
        (self.root / 'blender_tools.py').write_text('import nonexistent_b1_dependency_8271\n', encoding='utf-8')
        result = self.run_python('''
import agent
try:
    agent._load_blender_component()
except ModuleNotFoundError as exc:
    assert exc.name == 'nonexistent_b1_dependency_8271', repr(exc)
else:
    raise AssertionError('missing dependency was hidden')
''')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_no_provider_keeps_history_and_refuses_generation(self):
        # Real manager, unavailable loopback endpoint, no cloud or model process.
        result = self.run_python("""
import copy, socket
import agent, web_app
s = socket.socket()
s.bind(('127.0.0.1', 0))  # reserved but not listening
port = s.getsockname()[1]
manager = web_app.WebManager()
try:
    manager.base_url = f'http://127.0.0.1:{port}/v1'
    session = manager.session['id']
    before = copy.deepcopy(manager.session['messages'])
    state = manager.state_payload()
    assert state['session_id'] == session
    assert isinstance(state['sessions'], list) and isinstance(state['messages'], list)
    assert manager.model_readiness()['ready'] is False
    try:
        manager.send('synthetic request', expected_session_id=session)
    except web_app.ModelNotReady:
        pass
    else:
        raise AssertionError('generation accepted without a provider')
    assert manager.session['messages'] == before
    assert not manager.busy and manager.active_request is None
finally:
    manager.close()
    s.close()
""")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_desktop_route_starts_without_blender(self):
        proc = subprocess.Popen([sys.executable, '-u', 'web_app.py'], cwd=self.root, env=self.env,
                                text=True, encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            lines = []

            def read_port():
                for line in proc.stdout:
                    lines.append(line)
                    if re.search(r'http://127\.0\.0\.1:(\d+)/desktop/', line):
                        return

            reader = threading.Thread(target=read_port, daemon=True)
            reader.start()
            reader.join(15)
            self.assertFalse(reader.is_alive(), 'Desktop startup timed out')
            matches = re.findall(r'http://127\.0\.0\.1:(\d+)/desktop/', ''.join(lines))
            self.assertTrue(matches, repr(lines))
            port = int(matches[0])
            origin = f'http://127.0.0.1:{port}'
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(origin + '/desktop/', timeout=5) as response:
                self.assertEqual(response.status, 200)
                page = response.read().decode('utf-8')
                self.assertIn('Ai-lokai Desktop', page)
                self.assertIn('text/html', response.headers['Content-Type'])
                token = re.search(r'name="b1-csrf" content="([^"]+)"', page).group(1)
            with opener.open(origin + '/desktop/app.js', timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn('application/javascript', response.headers['Content-Type'])
                self.assertIn('desktopLive', response.read().decode('utf-8'))
            with self.assertRaises(urllib.error.HTTPError) as old_root:
                opener.open(origin + '/', timeout=5)
            self.assertEqual(old_root.exception.code, 404)

            body = json.dumps({'action': 'state'}).encode('utf-8')
            request = urllib.request.Request(origin + '/api/b1', data=body, headers={
                'Content-Type': 'application/json', 'X-CSRF-Token': token, 'Origin': origin,
            }, method='POST')
            with opener.open(request, timeout=5) as response:
                state = json.load(response)
            self.assertTrue(state['ok'], state)
            self.assertIsInstance(state['state']['messages'], list)
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
