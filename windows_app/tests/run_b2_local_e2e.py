"""Exercise the actual B2 launcher in a clean copy using a synthetic loopback API."""
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import time
import threading
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        body = (b'{"value":16384}' if self.path == '/api/extra/true_max_context_length'
                else b'{"data":[{"id":"synthetic-b2-model"}]}')
        self.send_response(200); self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.inputs.append(payload)
        messages = payload.get('messages', [])
        tool_result = any('Результат инструмента run_command:' in str(m.get('content', '')) for m in messages)
        last_user = next((m.get('content', '') for m in reversed(messages) if m.get('role') == 'user'), '')
        if last_user == 'incremental':
            self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.end_headers()
            try:
                for count in (10, 30):
                    data = {'choices':[{'delta':{'content':'x'},'finish_reason':None}], 'usage':{'completion_tokens':count}}
                    self.wfile.write(('data: '+json.dumps(data)+'\n\n').encode()); self.wfile.flush(); time.sleep(1.1)
                data = {'choices':[{'delta':{},'finish_reason':'stop'}], 'usage':{'prompt_tokens':12,'completion_tokens':30,'total_tokens':42}}
                self.wfile.write(('data: '+json.dumps(data)+'\n\ndata: [DONE]\n\n').encode()); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError): pass
            return
        if last_user == 'test tool' and not tool_result:
            call = {'index':0, 'id':'b2-test-call', 'type':'function',
                    'function':{'name':'run_command', 'arguments':json.dumps({'command':'echo b2synthetic'})}}
            chunks = [{'choices':[{'delta':{'tool_calls':[call]},'finish_reason':'tool_calls'}]}]
        else:
            chunks = [
            {'choices':[{'delta':{'reasoning_content':'synthetic thought'},'finish_reason':None}]},
            {'choices':[{'delta':{'content':'**synthetic response**'},'finish_reason':None}]},
            {'choices':[{'delta':{},'finish_reason':'stop'}], 'usage':{'prompt_tokens':12,'completion_tokens':4,'total_tokens':16}},
            ]
        body = b''.join(('data: '+json.dumps(c)+'\n\n').encode() for c in chunks)+b'data: [DONE]\n\n'
        self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.send_header('Content-Length',str(len(body)))
        self.end_headers(); self.wfile.write(body)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    # Refuse to use or contact an existing service. Binding must succeed first.
    provider = Server(('127.0.0.1',5001), Handler)
    provider.inputs = []
    thread = threading.Thread(target=provider.serve_forever,daemon=True); thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'B2'; copy.mkdir()
            if os.environ.get('B2_TEST_ARCHIVE'):
                with zipfile.ZipFile(os.environ['B2_TEST_ARCHIVE']) as archive:
                    archive.extractall(copy)
            else:
                for name in ('b2_launch.py','agent.py','web_app.py','workspace_ops.py',
                             'workspace_metrics.py','arena_security.py','project_policy.py','runtime_paths.py',
                             'desktop_modules.py','arena_ledger.py','pick_model.py'):
                    shutil.copy2(ROOT/name, copy/name)
                shutil.copytree(ROOT/'windows_app/frontend',copy/'windows_app/frontend')
                shutil.copytree(ROOT/'windows_app/backend',copy/'windows_app/backend', ignore=shutil.ignore_patterns('__pycache__'))
            if not (copy/'agent_modules').exists():
                shutil.copytree(ROOT/'agent_modules', copy/'agent_modules',
                                ignore=shutil.ignore_patterns('__pycache__'))
            if not (copy/'tools').exists():
                shutil.copytree(ROOT/'tools', copy/'tools',
                                ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            env = dict(os.environ, AI_WEB_NO_BROWSER='1', LLM_BASE_URL='https://must-not-be-used.invalid/v1')
            # B2 strips AI_WEB_NO_BROWSER too; prevent a real browser from opening in this test.
            env['BROWSER'] = 'true'
            proc = subprocess.Popen([sys.executable,'-I','-u',str(copy/'b2_launch.py')], cwd=copy, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                assert proc.stdout
                found = threading.Event(); output = []
                def reader():
                    for line in proc.stdout:
                        output.append(line)
                        if 'Локальный Desktop HTTP runtime запущен' in line: found.set()
                threading.Thread(target=reader,daemon=True).start()
                if not found.wait(15): raise RuntimeError('launcher failed: '+''.join(output))
                subprocess.run(['node',str(ROOT/'windows_app/tests/b2_local_browser.cjs')],env=env,check=True,timeout=45)
                assert list((copy/'B2_DATA'/'chats').glob('*.json'))
                assert any(item.get('max_tokens') == 96 for item in provider.inputs), provider.inputs
                assert not (copy/'chats').exists()
            finally:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired: proc.kill(); proc.wait(timeout=5)
    finally:
        provider.shutdown(); provider.server_close(); thread.join(5)


if __name__ == '__main__': main()
