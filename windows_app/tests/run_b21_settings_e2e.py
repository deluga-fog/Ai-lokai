"""Synthetic isolated browser/provider test; no network to a real model."""
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[2]

class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        data = {'value': 16384} if self.path.endswith('true_max_context_length') else {'data':[{'id':'synthetic-b2-model'},{'id':'synthetic-other-model'}]}
        self.respond(json.dumps(data).encode(), 'application/json')
    def respond(self, body, content_type):
        self.send_response(200); self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.inputs.append(payload)
        if payload.get('stream'):
            chunk = {'choices':[{'delta':{'content':'stream synthetic response'},'finish_reason':'stop'}]}
            self.respond(('data: '+json.dumps(chunk)+'\n\ndata: [DONE]\n\n').encode(), 'text/event-stream')
        else:
            result = {'choices':[{'message':{'role':'assistant','content':'settings synthetic response'},'finish_reason':'stop'}], 'usage':{'prompt_tokens':4,'completion_tokens':3,'total_tokens':7}}
            self.respond(json.dumps(result).encode(), 'application/json')

class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True

def main():
    provider = Server(('127.0.0.1',5001), Provider); provider.inputs=[]
    threading.Thread(target=provider.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            copy=Path(tmp)/'app'; copy.mkdir()
            for name in ('b2_launch.py','agent.py','web_app.py','workspace_ops.py','workspace_metrics.py','arena_security.py','project_policy.py','runtime_paths.py','desktop_modules.py','arena_ledger.py','pick_model.py'):
                shutil.copy2(ROOT/name, copy/name)
            shutil.copytree(ROOT/'agent_modules', copy/'agent_modules',
                            ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT/'tools', copy/'tools',
                            ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            shutil.copytree(ROOT/'windows_app/frontend',copy/'windows_app/frontend')
            shutil.copytree(ROOT/'windows_app/backend',copy/'windows_app/backend',ignore=shutil.ignore_patterns('__pycache__'))
            workspace = Path(tmp)/'chosen-workspace'; workspace.mkdir()
            env=dict(os.environ, BROWSER='true', B21_PROFILE=str(Path(tmp)/'browser'), B21_WORKSPACE=str(workspace))
            for phase in ('first','second'):
                proc=subprocess.Popen([sys.executable,'-I','-u',str(copy/'b2_launch.py')],cwd=copy,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
                lines=[]; ready=threading.Event()
                def read():
                    for line in proc.stdout:
                        lines.append(line)
                        if 'Локальный Desktop HTTP runtime запущен' in line: ready.set()
                threading.Thread(target=read,daemon=True).start()
                try:
                    if not ready.wait(15): raise RuntimeError('launcher failed: '+''.join(lines))
                    subprocess.run(['node',str(ROOT/'windows_app/tests/b21_settings_browser.cjs')],env=dict(env,B21_PHASE=phase),check=True,timeout=80)
                finally:
                    proc.terminate()
                    try: proc.wait(timeout=5)
                    except subprocess.TimeoutExpired: proc.kill(); proc.wait(timeout=5)
            assert len(provider.inputs)>=3, provider.inputs
            for payload in provider.inputs[:2]:
                names = [tool.get('function', {}).get('name') for tool in payload.get('tools', [])]
                assert 'run_command' in names and 'web_search' not in names and 'web_fetch' not in names, names
                assert payload['stream'] is False and payload['model']=='synthetic-other-model', payload
                assert [payload[k] for k in ('max_tokens','temperature','top_p','top_k','repetition_penalty')] == [77,0.6,0.75,45,1.15], payload
            payload=provider.inputs[-1]
            user_message = next(m['content'] for m in reversed(payload['messages']) if m.get('role') == 'user')
            assert 'attachment synthetic' in user_message and 'notes.txt' in user_message, user_message
            assert payload['stream'] is True and 'temperature' not in payload and 'top_k' not in payload, payload
            assert payload['max_tokens']==77 and payload['top_p']==0.75 and payload['repetition_penalty']==1.15, payload
            chats = list((copy/'B2_DATA/chats').glob('*.json'))
            assert chats
            assert any('web' in json.loads(path.read_text(encoding='utf-8')).get('disabled_components', []) for path in chats)
            assert list(workspace.iterdir()), 'new chat did not use selected workspace'
            assert len(list(workspace.rglob('uncertain.txt'))) == 1, 'ambiguous upload was retried or lost'
            assert len(list(workspace.rglob('notes.txt'))) == 1, 'attachment was not saved exactly once'
            print('B2.1 settings survived backend restart; real synthetic payloads stream/non-stream: OK')
    finally:
        provider.shutdown();provider.server_close()

if __name__=='__main__': main()
