"""Exercise the actual in-process backend shutdown during a held synthetic stream."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BackendLifecycleTest(unittest.TestCase):
    def test_active_generation_is_cancelled_and_backend_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('desktop_exe.py','desktop_data.py','desktop_telemetry.py','desktop_modules.py','arena_ledger.py',
                         'b2_launch.py','agent.py','web_app.py','workspace_ops.py','workspace_metrics.py',
                         'arena_security.py','project_policy.py','runtime_paths.py'):
                shutil.copy2(ROOT / name, root / name)
            shutil.copytree(ROOT / 'agent_modules', root / 'agent_modules',
                            ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'tools', root / 'tools',
                            ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            shutil.copytree(ROOT / 'windows_app/frontend',root/'windows_app/frontend')
            shutil.copytree(ROOT / 'windows_app/backend',root/'windows_app/backend',ignore=shutil.ignore_patterns('__pycache__'))
            code = r'''
import json, os, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from b2_launch import b2_environment
root = Path.cwd()
env = b2_environment(root, dict(os.environ))
os.environ.clear(); os.environ.update(env)
os.environ['AI_WEB_PORT'] = '0'
os.environ['AI_RESOURCE_MONITOR'] = '1'
first = threading.Event(); release = threading.Event()
class Provider(BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def do_GET(self):
  b=b'{"data":[{"id":"fake"}]}'
  self.send_response(200); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
 def do_POST(self):
  self.rfile.read(int(self.headers['Content-Length']))
  self.send_response(200); self.send_header('Content-Type','text/event-stream'); self.end_headers()
  try:
   self.wfile.write(b'data: {"choices":[{"delta":{"content":"first"},"finish_reason":null}]}\n\n'); self.wfile.flush()
   first.set(); release.wait(10)
  except OSError: pass
provider=ThreadingHTTPServer(('127.0.0.1',0),Provider)
threading.Thread(target=provider.serve_forever,daemon=True).start()
os.environ['LLM_BASE_URL']='http://127.0.0.1:%d/v1'%provider.server_address[1]
import web_app
from desktop_exe import DesktopBackend
backend=DesktopBackend(web_app)
url=backend.start()
manager=backend.manager
manager.send('synthetic test')
assert first.wait(5), 'no active stream'
started=time.monotonic(); backend.close()
assert time.monotonic()-started < 8, 'backend failed to stop'
assert not manager.busy
assert backend.server is None
assert urllib.request.urlopen('http://127.0.0.1:%d/v1/models'%provider.server_address[1],timeout=2).status == 200
release.set(); provider.shutdown(); provider.server_close()
'''
            result = subprocess.run([sys.executable, '-c', code], cwd=root, text=True, capture_output=True, timeout=30,
                                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__': unittest.main()
