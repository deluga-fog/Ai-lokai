"""Isolated Desktop integration test: fake provider, disposable data, no real models.

Requires playwright-core and CHROMIUM_PATH. Invalid GGUF/mmproj byte fixtures test
that the catalog rejects them; no model is loaded. All state is temporary.
"""
import base64
import hashlib
import json
import io
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading

from run_b21_settings_e2e import Provider, Server

ROOT = Path(__file__).resolve().parents[2]


def synthetic_wav():
    samples = bytes(3200)
    sample_rate = 16000
    return (b'RIFF' + struct.pack('<I', 36 + len(samples)) + b'WAVEfmt ' +
            struct.pack('<IHHIIHH', 16, 1, 1, sample_rate, sample_rate * 2, 2, 16) +
            b'data' + struct.pack('<I', len(samples)) + samples)


class MigrationProvider(Provider):
    def do_GET(self):
        if self.path == '/api/extra/version':
            self.respond(json.dumps({'version':'synthetic-voice', 'transcribe':True, 'tts':True}).encode(), 'application/json')
        elif self.path == '/v1/audio/voices':
            self.respond(json.dumps({'voices':[{'voice_id':'synthetic-voice'}]}).encode(), 'application/json')
        else:
            super().do_GET()

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        payload = json.loads(body)
        if self.path == '/api/extra/transcribe':
            self.server.voice_transcriptions.append(payload)
            self.respond(json.dumps({'text':'synthetic spoken query'}).encode(), 'application/json')
            return
        if self.path == '/v1/audio/speech':
            self.server.voice_speech.append(payload)
            wav = synthetic_wav()
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            self.send_header('Content-Length', str(len(wav)))
            self.end_headers()
            self.wfile.write(wav)
            return
        if 'background browser stop' in json.dumps(payload.get('messages', [])):
            self.server.inputs.append(payload)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.close_connection = True
            chunk = {'choices':[{'delta':{'content':'slow synthetic stream fragment'},'finish_reason':None}]}
            self.wfile.write(('data: ' + json.dumps(chunk) + '\n\n').encode())
            self.wfile.flush()
            self.server.slow_started.set()
            self.server.slow_release.wait(10)
            try:
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
            except OSError:
                pass
            return
        # Rewind a bounded body into an in-memory stream so the existing fake
        # provider implementation handles ordinary requests unchanged.
        self.rfile = io.BytesIO(body)
        super().do_POST()


class ReviewerProvider(Provider):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.inputs.append(payload)
        content = json.dumps({'verdict':'ok', 'issues':[], 'correction_instructions':''})
        result = {'choices':[{'message':{'role':'assistant','content':content},'finish_reason':'stop'}]}
        self.respond(json.dumps(result).encode(), 'application/json')


PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/mV0AAAAASUVORK5CYII=')


def main():
    for port in (5001, 5002, 18765):
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError(f'Port {port} is already occupied; do not stop unrelated processes.')
    provider = Server(('127.0.0.1', 5001), MigrationProvider)
    provider.inputs = []
    provider.voice_transcriptions = []
    provider.voice_speech = []
    provider.slow_started = threading.Event()
    provider.slow_release = threading.Event()
    reviewer = Server(('127.0.0.1', 5002), ReviewerProvider)
    reviewer.inputs = []
    threading.Thread(target=provider.serve_forever, daemon=True).start()
    threading.Thread(target=reviewer.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix='desktop-migration-e2e-') as tmp:
            root = Path(tmp) / 'app'
            root.mkdir()
            for name in ('b2_launch.py', 'agent.py', 'web_app.py', 'workspace_ops.py',
                         'workspace_metrics.py', 'arena_security.py', 'project_policy.py', 'runtime_paths.py',
                         'desktop_modules.py', 'arena_ledger.py', 'pick_model.py', 'blender_tools.py',
                         'blender_render.py', 'blender_inspect.py'):
                shutil.copy2(ROOT / name, root / name)
            shutil.copytree(ROOT / 'agent_modules', root / 'agent_modules',
                            ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'tools', root / 'tools',
                            ignore=shutil.ignore_patterns('__pycache__', 'tests'))
            shutil.copytree(ROOT / 'windows_app/frontend', root / 'windows_app/frontend')
            shutil.copytree(ROOT / 'windows_app/backend', root / 'windows_app/backend', ignore=shutil.ignore_patterns('__pycache__'))
            # b2_launch sets AI_DATA_DIR to root/B2_DATA; RuntimePaths.skills is data/skills.
            skills_root = root / 'B2_DATA' / 'skills'
            note = skills_root / 'run_command' / 'MY_NOTES.md'
            note.parent.mkdir(parents=True)
            note.write_text('PRIVATE-NOTES-SENTINEL', encoding='utf-8')
            assert note.is_file() and note.read_text(encoding='utf-8') == 'PRIVATE-NOTES-SENTINEL'
            logs = root / 'B2_DATA/server_logs'
            logs.mkdir(parents=True)
            (logs / 'koboldcpp_5001.log').write_text('<img src=x onerror=alert(1)> synthetic log', encoding='utf-8')
            models = root / 'B2_DATA/models'
            models.mkdir(parents=True)
            # Intentionally invalid byte fixtures: neither is an actual model/projector.
            (models / 'demo-Q4.gguf').write_bytes(b'fixture-not-a-model')
            (models / 'mmproj-demo-F16.gguf').write_bytes(b'fixture-not-a-projector')
            # Exercise absolute paths containing Unicode and spaces through the UI/API.
            manual_models = Path(tmp) / 'manual models Ω'
            manual_models.mkdir()
            manual_model = manual_models / 'manual-Q4.gguf'
            manual_model_bytes = b'GGUF' + (3).to_bytes(4, 'little') + b'manual header-only synthetic fixture'
            manual_model.write_bytes(manual_model_bytes)
            # A separate selected directory proves the Desktop reads existing files in-place.
            existing_models = Path(tmp) / 'existing models Ω'
            existing_models.mkdir()
            external_model = existing_models / 'existing-Q4.gguf'
            external_model_bytes = b'GGUF' + (3).to_bytes(4, 'little') + b'header-only synthetic fixture'
            external_model.write_bytes(external_model_bytes)
            (existing_models / 'mmproj-existing-F16.gguf').write_bytes(
                b'GGUF' + (3).to_bytes(4, 'little') + b'projector header-only synthetic fixture')
            # An old-format chat exercises migration of archived delegation/Reviewer data.
            # It has no interaction_mode by design; loading it must mark the old trace cancelled.
            legacy_chats = root / 'B2_DATA/chats'
            legacy_chats.mkdir(parents=True)
            legacy_answer = 'Saved answer from a legacy chat.'
            legacy_task = 'Legacy task <img src=x onerror=alert(1)>'
            legacy_result = 'Historical child result <svg onload=alert(1)>'
            legacy_id = 'legacy-migration-fixture'
            legacy_call = '<tool>' + json.dumps(
                {'name':'run_agent', 'args':{'task':legacy_task}}, ensure_ascii=False) + '</tool>'
            legacy_record = {
                'id': legacy_id,
                'created': '2026-01-01T00:00:00',
                'updated': '2099-12-31T23:59:59',
                'messages': [
                    {'role':'system', 'content':'Old system prompt.'},
                    {'role':'user', 'content':'Old request with retired delegation.'},
                    {'role':'assistant', 'content':legacy_call},
                    {'role':'tool', 'content':'Результат инструмента run_agent: ' + legacy_result},
                    {'role':'assistant', 'content':legacy_answer},
                ],
                'ui_details': [{
                    'answer_hash': hashlib.sha256(legacy_answer.encode('utf-8')).hexdigest(),
                    'review': 'Historical synthetic Reviewer note; do not invoke again.',
                    'tools': [{'name':'run_agent', 'args':{'task':legacy_task},
                               'status':'owner-cancelled', 'result':legacy_result}],
                }],
            }
            (legacy_chats / f'{legacy_id}.json').write_text(
                json.dumps(legacy_record, ensure_ascii=False), encoding='utf-8')
            (root / 'primary_server.conf').write_text('model=demo-Q4.gguf\n', encoding='utf-8')
            (root / 'agent_reviewer.conf').write_text('enabled=1\nmodel=synthetic-reviewer\nport=5002\n', encoding='utf-8')
            env = dict(os.environ, BROWSER='true', B21_PROFILE=str(Path(tmp) / 'browser'),
                      B21_MODEL_DIRECTORY=str(existing_models),
                      B21_MANUAL_MODEL_DIRECTORY=str(manual_models))
            dictionary_only = os.environ.get('B21_DICTIONARY_ONLY') == '1'
            phases = ('first',) if dictionary_only else ('first', 'second')
            for phase in phases:
                proc = subprocess.Popen([sys.executable, '-I', '-u', str(root / 'b2_launch.py')], cwd=root,
                                        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                lines = []
                ready = threading.Event()
                def read():
                    for line in proc.stdout:
                        lines.append(line)
                        if 'Локальный Desktop HTTP runtime запущен' in line:
                            ready.set()
                threading.Thread(target=read, daemon=True).start()
                try:
                    if not ready.wait(15):
                        raise RuntimeError('launcher failed: ' + ''.join(lines))
                    try:
                        subprocess.run(['node', str(ROOT / 'windows_app/tests/migration_browser.cjs')],
                                       env=dict(env, B21_PHASE=phase), check=True, timeout=120)
                        if phase == 'first' and not dictionary_only:
                            assert provider.slow_started.is_set(), 'active task stop scenario did not reach the provider'
                    finally:
                        provider.slow_release.set()
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
            if dictionary_only:
                return
            assert len(provider.voice_transcriptions) == 1, provider.voice_transcriptions
            transcription = provider.voice_transcriptions[0]
            audio_bytes = base64.b64decode(transcription['audio_data'], validate=True)
            assert audio_bytes[:4] == b'RIFF' and audio_bytes[8:12] == b'WAVE'
            assert transcription.get('langcode') == 'ru' and transcription.get('suppress_non_speech') is True
            assert len(provider.voice_speech) == 1, provider.voice_speech
            speech = provider.voice_speech[0]
            assert speech.get('input') == 'Synthetic local speech.' and speech.get('voice') == 'synthetic-voice', speech
            assert speech.get('language') == 'ru' and speech.get('response_format') == 'wav', speech
            vision_payloads = []
            policy_payloads = []
            for payload in provider.inputs:
                tool_names = {tool.get('function', {}).get('name') for tool in payload.get('tools', [])}
                assert 'run_agent' not in tool_names, tool_names
                assert not any(isinstance(message, dict) and 'Ты субагент:' in str(message.get('content', ''))
                               for message in payload.get('messages', [])), payload
                user = next((m.get('content') for m in reversed(payload.get('messages', [])) if m.get('role') == 'user'), None)
                if isinstance(user, list) and any('vision browser request' in p.get('text', '') for p in user if isinstance(p, dict)):
                    vision_payloads.append((payload, user))
                if isinstance(user, str) and 'project policy check' in user:
                    policy_payloads.append(payload)
            assert len(vision_payloads) == 1, 'vision request missing or repeated'
            assert not reviewer.inputs, f'retired Reviewer must not be invoked: {reviewer.inputs}'
            image_urls = [p['image_url']['url'] for p in vision_payloads[0][1] if p.get('type') == 'image_url']
            assert len(image_urls) == 1 and image_urls[0].startswith('data:image/png;base64,')
            assert base64.b64decode(image_urls[0].split(',', 1)[1]) == PNG
            assert any('browser-image.png' in p.get('text', '') for p in vision_payloads[0][1])
            assert len(policy_payloads) == 1, 'policy request missing or repeated'
            names = {t.get('function', {}).get('name') for t in policy_payloads[0].get('tools', [])}
            assert not names.intersection({'run_command', 'write_file', 'web_search', 'web_fetch'}), names
            assert len(list((root / 'B2_DATA/workspaces').rglob('browser-image.png'))) == 1
            assert external_model.read_bytes() == external_model_bytes, 'selecting an existing model modified its source file'
            assert manual_model.read_bytes() == manual_model_bytes, 'manual directory selection modified its source file'
            assert {path.name for path in existing_models.iterdir()} == {
                'existing-Q4.gguf', 'mmproj-existing-F16.gguf'}, 'selection wrote files into the existing models folder'
            assert {path.name for path in manual_models.iterdir()} == {
                'manual-Q4.gguf'}, 'manual path application wrote into the selected models folder'
            assert not (models / external_model.name).exists(), 'selecting an existing model copied it into Desktop data'
            print('Migration browser tests: archived run_agent/Reviewer history migrated without re-execution; Agent schema excludes run_agent; no synthetic child/Reviewer request; external GGUF folder read-only; Blender status/versions; synthetic voice UI/API flow only (target-device operation unverified); dictionary opt-in, invalid-catalog rejection, mocked planner UI, vision, policy, usage, persistence and workspace retention OK')
    finally:
        provider.shutdown()
        reviewer.shutdown()
        provider.server_close()
        reviewer.server_close()


if __name__ == '__main__':
    main()
