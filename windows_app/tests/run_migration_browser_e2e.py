"""Isolated Desktop integration test: fake provider, disposable data, no real models.

Requires playwright-core and CHROMIUM_PATH. Invalid GGUF/mmproj byte fixtures test
that the catalog rejects them; no model is loaded. All state is temporary.
"""
import base64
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
        if self.path == '/__synthetic__/release-subagent':
            self.server.subagent_release.set()
            self.respond(b'released', 'text/plain')
        elif self.path == '/api/extra/version':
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
        if self.path.endswith('/chat/completions'):
            messages = payload.get('messages', [])
            system = str(messages[0].get('content', '')) if messages and isinstance(messages[0], dict) else ''
            if 'Ты субагент:' in system:
                self.server.inputs.append(payload)
                self.server.subagent_requests.append(payload)
                self.server.subagent_started.set()
                self.server.subagent_release.wait(12)
                result = {'choices':[{'message':{'role':'assistant','content':'Синтетический отчёт субагента.'},'finish_reason':'stop'}]}
                self.respond(json.dumps(result, ensure_ascii=False).encode(), 'application/json')
                return
            has_subagent_trigger = any(isinstance(item, dict) and item.get('role') == 'user'
                                        and 'synthetic subagent request' in str(item.get('content', ''))
                                        for item in messages)
            last = messages[-1] if messages and isinstance(messages[-1], dict) else {}
            last_content = str(last.get('content', ''))
            is_new_subagent_trigger = last.get('role') == 'user' and 'synthetic subagent request' in last_content
            is_subagent_tool_result = last.get('role') in {'user', 'tool'} and last_content.startswith('Результат инструмента run_agent:')
            if is_new_subagent_trigger or (has_subagent_trigger and is_subagent_tool_result):
                self.server.inputs.append(payload)
                if is_subagent_tool_result:
                    self.server.subagent_followups += 1
                    content = 'Synthetic parent final answer after subagent.'
                else:
                    self.server.subagent_tool_calls += 1
                    self.server.subagent_task = 'Synthetic task <img src=x onerror=alert(1)>'
                    content = '<tool>' + json.dumps({'name':'run_agent','args':{'task':self.server.subagent_task}}, ensure_ascii=False) + '</tool>'
                result = {'choices':[{'message':{'role':'assistant','content':content},'finish_reason':'tool_calls' if is_new_subagent_trigger else 'stop'}]}
                self.respond(json.dumps(result, ensure_ascii=False).encode(), 'application/json')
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
    provider.subagent_started = threading.Event()
    provider.subagent_release = threading.Event()
    provider.subagent_requests = []
    provider.subagent_tool_calls = 0
    provider.subagent_followups = 0
    provider.subagent_task = ''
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
            for name in ('b2_launch.py', 'agent.py', 'web_app.py', 'web_ui.html', 'workspace_ops.py',
                         'workspace_metrics.py', 'arena_security.py', 'project_policy.py', 'runtime_paths.py',
                         'pick_model.py', 'launcher_common.py', 'blender_tools.py',
                         'blender_render.py', 'blender_inspect.py'):
                shutil.copy2(ROOT / name, root / name)
            shutil.copytree(ROOT / 'windows_app/frontend', root / 'windows_app/frontend')
            shutil.copytree(ROOT / 'windows_app/backend', root / 'windows_app/backend', ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'web', root / 'web')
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
            # A separate selected directory proves the Desktop reads existing files in-place.
            existing_models = Path(tmp) / 'existing-models'
            existing_models.mkdir()
            external_model = existing_models / 'existing-Q4.gguf'
            external_model_bytes = b'GGUF' + (3).to_bytes(4, 'little') + b'header-only synthetic fixture'
            external_model.write_bytes(external_model_bytes)
            (existing_models / 'mmproj-existing-F16.gguf').write_bytes(
                b'GGUF' + (3).to_bytes(4, 'little') + b'projector header-only synthetic fixture')
            (root / 'primary_server.conf').write_text('model=demo-Q4.gguf\n', encoding='utf-8')
            (root / 'agent_reviewer.conf').write_text('enabled=1\nmodel=synthetic-reviewer\nport=5002\n', encoding='utf-8')
            env = dict(os.environ, BROWSER='true', B21_PROFILE=str(Path(tmp) / 'browser'),
                      B21_MODEL_DIRECTORY=str(existing_models))
            for phase in ('first', 'second'):
                proc = subprocess.Popen([sys.executable, '-I', '-u', str(root / 'b2_launch.py')], cwd=root,
                                        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                lines = []
                ready = threading.Event()
                def read():
                    for line in proc.stdout:
                        lines.append(line)
                        if 'Локальный браузерный чат запущен' in line:
                            ready.set()
                threading.Thread(target=read, daemon=True).start()
                try:
                    if not ready.wait(15):
                        raise RuntimeError('launcher failed: ' + ''.join(lines))
                    try:
                        subprocess.run(['node', str(ROOT / 'windows_app/tests/migration_browser.cjs')],
                                       env=dict(env, B21_PHASE=phase), check=True, timeout=120)
                        if phase == 'first':
                            assert provider.slow_started.is_set(), 'active task stop scenario did not reach the provider'
                            assert provider.subagent_started.is_set(), 'synthetic core subagent never reached its child model'
                    finally:
                        provider.slow_release.set()
                        provider.subagent_release.set()
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
            assert len(provider.voice_transcriptions) == 1, provider.voice_transcriptions
            transcription = provider.voice_transcriptions[0]
            audio_bytes = base64.b64decode(transcription['audio_data'], validate=True)
            assert audio_bytes[:4] == b'RIFF' and audio_bytes[8:12] == b'WAVE'
            assert transcription.get('langcode') == 'ru' and transcription.get('suppress_non_speech') is True
            assert len(provider.voice_speech) == 1, provider.voice_speech
            speech = provider.voice_speech[0]
            assert speech.get('input') == 'Synthetic local speech.' and speech.get('voice') == 'synthetic-voice', speech
            assert speech.get('language') == 'ru' and speech.get('response_format') == 'wav', speech
            assert provider.subagent_tool_calls == 1, provider.subagent_tool_calls
            assert provider.subagent_followups == 1, provider.subagent_followups
            assert len(provider.subagent_requests) == 1, provider.subagent_requests
            subagent_user = next(message.get('content') for message in provider.subagent_requests[0]['messages']
                                 if message.get('role') == 'user')
            assert subagent_user == provider.subagent_task, subagent_user
            vision_payloads = []
            policy_payloads = []
            translation_payloads = []
            for payload in provider.inputs:
                if any(m.get('role') == 'system' and 'Ты — профессиональный переводчик с английского на русский' in str(m.get('content', ''))
                       for m in payload.get('messages', []) if isinstance(m, dict)):
                    translation_payloads.append(payload)
                user = next((m.get('content') for m in reversed(payload.get('messages', [])) if m.get('role') == 'user'), None)
                if isinstance(user, list) and any('vision browser request' in p.get('text', '') for p in user if isinstance(p, dict)):
                    vision_payloads.append((payload, user))
                if isinstance(user, str) and 'project policy check' in user:
                    policy_payloads.append(payload)
            assert len(vision_payloads) == 1, 'vision request missing or repeated'
            assert len(translation_payloads) == 1, 'local translation missing or repeated'
            translation = translation_payloads[0]
            translation_user = next(m.get('content') for m in translation.get('messages', [])
                                    if isinstance(m, dict) and m.get('role') == 'user')
            assert json.loads(translation_user) == {'text':'I feel blue today.', 'context':'Mood idiom'}
            assert translation.get('stream') is False and not translation.get('tools')
            assert reviewer.inputs, 'configured synthetic reviewer was never called'
            assert all(not payload.get('tools') for payload in reviewer.inputs), 'reviewer must not receive tools'
            assert all('image_url' not in json.dumps(payload.get('messages', [])) for payload in reviewer.inputs), \
                'reviewer must not receive image bytes'
            image_urls = [p['image_url']['url'] for p in vision_payloads[0][1] if p.get('type') == 'image_url']
            assert len(image_urls) == 1 and image_urls[0].startswith('data:image/png;base64,')
            assert base64.b64decode(image_urls[0].split(',', 1)[1]) == PNG
            assert any('browser-image.png' in p.get('text', '') for p in vision_payloads[0][1])
            assert len(policy_payloads) == 1, 'policy request missing or repeated'
            names = {t.get('function', {}).get('name') for t in policy_payloads[0].get('tools', [])}
            assert not names.intersection({'run_command', 'write_file', 'web_search', 'web_fetch'}), names
            assert len(list((root / 'B2_DATA/workspaces').rglob('browser-image.png'))) == 1
            assert external_model.read_bytes() == external_model_bytes, 'selecting an existing model modified its source file'
            assert {path.name for path in existing_models.iterdir()} == {
                'existing-Q4.gguf', 'mmproj-existing-F16.gguf'}, 'selection wrote files into the existing models folder'
            assert not (models / external_model.name).exists(), 'selecting an existing model copied it into Desktop data'
            print('Migration browser tests: external GGUF folder selected read-only without copying; Blender status and separately confirmed versions action; real core run_agent with synthetic provider and active/completed Desktop diagnostics; synthetic local voice permission denial, capture/transcription/manual draft insertion/playback, invalid-catalog rejection, mocked planner UI, translation, vision, reviewer, policy, usage, persistence and workspace retention OK')
    finally:
        provider.shutdown()
        reviewer.shutdown()
        provider.server_close()
        reviewer.server_close()


if __name__ == '__main__':
    main()
