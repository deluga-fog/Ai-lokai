"""B1 browser integration against temporary program data and a fake loopback provider."""
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class FakeProvider(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond(200, b'{"data":[{"id":"fake"}]}', 'application/json')
    def respond(self, code, body, kind):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try: self.wfile.write(body); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError): pass
    def do_POST(self):
        if self.path in ('/__test/release_main', '/__test/release_cancel'):
            token = getattr(self.server, 'control_token', None)
            if not token or not secrets.compare_digest(self.headers.get('X-Test-Control', ''), token):
                self.respond(403, b'forbidden', 'text/plain')
                return
            gate = self.server.main_release if self.path.endswith('release_main') else getattr(self.server, 'cancel_release', None)
            sent = self.server.main_first_sent if self.path.endswith('release_main') else getattr(self.server, 'cancel_first_sent', None)
            if gate is None or sent is None or not sent.is_set() or gate.is_set():
                self.respond(409, b'no held first fragment', 'text/plain')
                return
            gate.set()
            if self.path.endswith('release_cancel'):
                self.server.cancel_releases += 1
            self.respond(200, b'released', 'text/plain')
            return
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = payload['messages']
        user = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), '')
        self.server.inputs.append(user)
        if user == 'provider_error':
            self.respond(500, b'fake error', 'text/plain')
            return
        if user == 'main_simple':
            self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers()
            try:
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"first streamed fragment"},"finish_reason":null}]}\n\n'); self.wfile.flush()
                if getattr(self.server, 'control_token', None):
                    self.server.main_first_sent.set()
                    if not self.server.main_release.wait(30):
                        self.server.main_release_timed_out = True
                        return
                else:
                    # Manual fake_provider.py remains usable without a test controller.
                    time.sleep(1.5)
                self.wfile.write(b'data: {"choices":[{"delta":{"content":" synthetic streamed answer"},"finish_reason":"stop"}]}\n\n'); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): pass
            return
        if user == 'cancel':
            first = b'data: {"choices":[{"delta":{"content":"waiting for stop"},"finish_reason":null}]}\n\n'
            self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.end_headers()
            try:
                if getattr(self.server, 'control_token', None):
                    self.server.cancel_release = threading.Event()
                    self.server.cancel_first_sent = threading.Event()
                self.wfile.write(first); self.wfile.flush()
                if getattr(self.server, 'control_token', None):
                    self.server.cancel_first_sent.set()
                    if not self.server.cancel_release.wait(30):
                        self.server.cancel_timed_out = True
                        return
                else:
                    time.sleep(4)
                self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): pass
            return
        if user == 'main_xss':
            chunks = [{'choices':[{'delta':{'content':'<img src=x onerror=alert(1)> synthetic'},'finish_reason':'stop'}]}]
        elif user == 'main_overflow':
            chunks = [{'choices':[{'delta':{'content':'z'},'finish_reason':None}]} for _ in range(1300)]
            chunks.append({'choices':[{'delta':{'content':' overflow finished'},'finish_reason':'stop'}]})
        elif user in ('permission', 'permission_allow'):
            delta = {'tool_calls':[{'index':0,'function':{'name':'run_command','arguments':json.dumps({'command':'python -c "print(17)"'})}}]}
            chunks = [{'choices':[{'delta':delta,'finish_reason':'tool_calls'}]}]
        else:
            chunks = [{'choices':[{'delta':{'reasoning_content':'synthetic thinking'},'finish_reason':None}]},
                      {'choices':[{'delta':{'content':'synthetic streamed answer'},'finish_reason':None}]},
                      {'choices':[{'delta':{},'finish_reason':'stop'}]}]
        body = ''.join('data: '+json.dumps(c)+'\n\n' for c in chunks).encode() + b'data: [DONE]\n\n'
        self.respond(200, body, 'text/event-stream')
    def log_message(self, *_args): pass


def main():
    provider = ThreadingHTTPServer(('127.0.0.1', 0), FakeProvider)
    provider.daemon_threads = True
    provider.inputs = []
    provider.control_token = secrets.token_urlsafe(24)
    provider.main_first_sent = threading.Event()
    provider.main_release = threading.Event()
    provider.main_release_timed_out = False
    provider.cancel_timed_out = False
    provider.cancel_releases = 0
    provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
    provider_thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix='ai-b1-live-') as tmp:
            root = Path(tmp)
            for file in ('agent.py','project_policy.py','runtime_paths.py','workspace_metrics.py','workspace_ops.py','arena_security.py',
                         'desktop_modules.py','arena_ledger.py','web_app.py'):
                shutil.copy2(ROOT / file, root / file)
            shutil.copytree(ROOT / 'agent_modules', root / 'agent_modules',
                            ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'tools', root / 'tools',
                            ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            for folder in ('backend', 'frontend'):
                shutil.copytree(ROOT / 'windows_app' / folder, root / 'windows_app' / folder,
                                ignore=shutil.ignore_patterns('__pycache__'))
            env = {k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','USERPROFILE','NODE_PATH','LD_LIBRARY_PATH','CHROMIUM_PATH'}}
            env.update({'PYTHONDONTWRITEBYTECODE':'1','PYTHONIOENCODING':'utf-8','AI_WORK_MODE':'chat',
                        'AI_WEB_NO_BROWSER':'1','AI_DESKTOP_B1':'1','AI_WEB_PORT':'0','NO_PROXY':'*',
                        'AGENT_WORKSPACE_DIR':str(root/'workspace'),'AI_CHAT_DIR':str(root/'chats'),
                        'LLM_BASE_URL':f'http://127.0.0.1:{provider.server_address[1]}/v1'})
            proc = subprocess.Popen([sys.executable,'-u','web_app.py'],cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
            try:
                lines=[]
                def find_port():
                    for line in proc.stdout:
                        lines.append(line)
                        if re.search(r'http://127\.0\.0\.1:(\d+)/', line): return
                reader=threading.Thread(target=find_port,daemon=True); reader.start(); reader.join(15)
                if reader.is_alive(): raise RuntimeError('backend startup timeout')
                found=re.findall(r'http://127\.0\.0\.1:(\d+)/',''.join(lines))
                if not found: raise RuntimeError('backend startup failed: '+''.join(lines))
                port=int(found[0])
                connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                connection.request('GET', '/desktop/')
                response=connection.getresponse()
                assert response.status == 200
                assert response.getheader('X-Frame-Options') == 'DENY'
                assert "frame-ancestors 'none'" in response.getheader('Content-Security-Policy')
                assert "'unsafe-inline'" not in response.getheader('Content-Security-Policy')
                desktop_html = response.read().decode('utf-8')
                connection.close()
                csrf_match = re.search(r'<meta name="b1-csrf" content="([^"]+)"', desktop_html)
                assert csrf_match, 'approved Desktop shell should carry its per-runtime CSRF token'
                csrf_token = csrf_match.group(1)
                for asset in ('i18n.js', 'features/voice/index.js', 'features/voice/api.js', 'features/voice/voice.css'):
                    connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                    connection.request('GET', '/desktop/' + asset)
                    response=connection.getresponse()
                    assert response.status == 200, (asset,response.status)
                    assert response.getheader('Content-Type', '').startswith(
                        'text/css' if asset.endswith('.css') else 'application/javascript'), asset
                    response.read(); connection.close()
                for retired in ('/', '/static/app.js', '/static/app.css', '/api/state', '/api/events',
                                '/desktop-b1/', '/desktop-b1/live.js', '/desktop-b1/live.css',
                                '/desktop/../../agent.py', '/desktop/live.html', '/desktop/services/unknown.js'):
                    connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                    connection.request('GET',retired)
                    response=connection.getresponse(); assert response.status == 404, (retired,response.status)
                    response.read(); connection.close()
                retired_posts = ('/api/upload', '/api/send', '/api/translate', '/api/stop',
                                 '/api/permission', '/api/new', '/api/load', '/api/shutdown')
                for retired in retired_posts:
                    connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                    connection.request('POST',retired,body='{}',headers={
                        'Content-Type':'application/json', 'X-CSRF-Token':csrf_token,
                        'Origin':f'http://127.0.0.1:{port}'})
                    response=connection.getresponse(); assert response.status == 404, (retired,response.status)
                    response.read(); connection.close()
                # Existing Host/Origin/CSRF boundaries remain enforced on new routes.
                for headers in ({}, {'Origin':'http://evil.example'}, {'Host':'evil.example'}):
                    connection=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                    connection.request('POST','/api/b1',body='{"action":"state"}',headers={'Content-Type':'application/json',**headers})
                    response=connection.getresponse(); assert response.status == 403, response.status
                    response.read(); connection.close()
                env['B1_TEST_URL']=f'http://127.0.0.1:{port}'
                env['B1_FAKE_CONTROL_URL']=f'http://127.0.0.1:{provider.server_address[1]}/__test/release_main'
                env['B1_FAKE_CANCEL_URL']=f'http://127.0.0.1:{provider.server_address[1]}/__test/release_cancel'
                env['B1_FAKE_CONTROL_TOKEN']=provider.control_token
                subprocess.run(['node',str(ROOT/'windows_app/tests/b1_desktop_live.cjs')],cwd=ROOT,env=env,check=True,timeout=90)
                subprocess.run(['node',str(ROOT/'windows_app/tests/dpi_browser.cjs')],cwd=ROOT,env=env,check=True,timeout=180)
                assert provider.main_first_sent.is_set() and provider.main_release.is_set()
                assert not provider.main_release_timed_out and not provider.cancel_timed_out, 'browser did not release a held provider stream'
                assert provider.cancel_releases == 1, provider.cancel_releases
                if os.environ.get('B1_MEASURE_BASELINE') == '1':
                    subprocess.run(['node',str(ROOT/'windows_app/tests/b1_perf_browser.cjs'),'--baseline'],cwd=ROOT,env=env,check=True,timeout=90)
                subprocess.run(['node',str(ROOT/'windows_app/tests/b1_perf_browser.cjs')],cwd=ROOT,env=env,check=True,timeout=90)
                for prompt in ('composer_enter', 'composer_ctrl_enter', 'main_simple', 'permission', 'permission_allow', 'cancel', 'main_lost', 'main_xss', 'main_overflow'):
                    assert provider.inputs.count(prompt) == 1, (prompt, provider.inputs)
                assert sum('Результат инструмента run_command:' in value and '17' in value for value in provider.inputs) == 1, provider.inputs
            finally:
                proc.terminate()
                try: proc.communicate(timeout=5)
                except subprocess.TimeoutExpired: proc.kill(); proc.communicate(timeout=5)
    finally:
        provider.main_release.set()  # do not leave a waiting test thread on failure
        if getattr(provider, 'cancel_release', None): provider.cancel_release.set()
        provider.shutdown(); provider.server_close(); provider_thread.join(5)


if __name__ == '__main__': main()
