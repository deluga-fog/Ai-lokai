import base64
import json
import os
import struct
import tempfile
import threading
import unittest
import urllib.request
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import web_app
import pick_model


def _manager(base_url="http://127.0.0.1:5001/v1"):
    manager = object.__new__(web_app.WebManager)
    manager.lock = threading.RLock()
    manager.base_url = base_url
    manager.busy = False
    manager.translation_busy = False
    manager.voice_busy = False
    manager.closed = False
    manager.shutdown_requested = False
    return manager


def _minimal_wav():
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36, b"WAVE", b"fmt ", 16, 1, 1,
        16000, 32000, 2, 16, b"data", 0,
    )


class _StubKoboldHandler(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, *_args):
        return

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).requests.append(("GET", self.path, None))
        if self.path == "/v1/models":
            self._send(200, b'{"data":[{"id":"stub"}]}', "application/json")
        elif self.path == "/api/extra/version":
            body = json.dumps({"version": "stub-build", "transcribe": True, "tts": True}).encode()
            self._send(200, body, "application/json")
        elif self.path == "/v1/audio/voices":
            self._send(200, b'{"voices":[{"voice_id":"ru-stub"}]}', "application/json")
        else:
            self._send(404, b'{"error":"not found"}', "application/json")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        payload = json.loads(raw.decode("utf-8"))
        type(self).requests.append(("POST", self.path, payload))
        if self.path == "/api/extra/transcribe":
            self._send(200, json.dumps({"text": "Проверка локального stub."}, ensure_ascii=False).encode(),
                       "application/json")
        elif self.path == "/v1/audio/speech":
            self._send(200, _minimal_wav() + b"\0\0", "audio/wav")
        else:
            self._send(404, b'{"error":"not found"}', "application/json")


class _FakeAudioResponse:
    def __init__(self, body, content_type="audio/wav"):
        self.body = body
        self.headers = Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def getcode(self):
        return 200

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]


class LocalKoboldStubIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _StubKoboldHandler.requests = []
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _StubKoboldHandler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        _StubKoboldHandler.requests = []

    def test_loopback_redirect_is_not_followed_to_another_server(self):
        class TargetHandler(BaseHTTPRequestHandler):
            hits = 0

            def log_message(self, *_args):
                return

            def do_GET(self):
                type(self).hits += 1
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        target = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
        target.daemon_threads = True
        target_thread = threading.Thread(target=target.serve_forever, daemon=True)
        target_thread.start()

        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{target.server_port}/collect")
                self.send_header("Content-Length", "0")
                self.end_headers()

        source = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        source.daemon_threads = True
        source_thread = threading.Thread(target=source.serve_forever, daemon=True)
        source_thread.start()
        try:
            manager = _manager(f"http://127.0.0.1:{source.server_port}/v1")
            with self.assertRaises(RuntimeError):
                manager._voice_json_request(f"http://127.0.0.1:{source.server_port}/api/extra/version")
            self.assertEqual(TargetHandler.hits, 0)
        finally:
            source.shutdown()
            source.server_close()
            source_thread.join(timeout=2)
            target.shutdown()
            target.server_close()
            target_thread.join(timeout=2)

    def test_model_readiness_bypasses_system_proxy_for_loopback(self):
        manager = _manager(self.base_url)
        proxy_env = {
            "HTTP_PROXY": "http://127.0.0.1:1",
            "http_proxy": "http://127.0.0.1:1",
            "NO_PROXY": "",
            "no_proxy": "",
        }
        with patch.dict(os.environ, proxy_env):
            self.assertTrue(manager.model_readiness()["ready"])

    def test_status_transcription_and_tts_round_trip_to_local_stub(self):
        manager = _manager(self.base_url)
        status = manager.voice_status()
        self.assertEqual(status["version"], "stub-build")
        self.assertEqual(status["voices"], ["ru-stub"])

        transcript = manager.transcribe_voice(base64.b64encode(_minimal_wav()).decode("ascii"))
        self.assertEqual(transcript["text"], "Проверка локального stub.")

        audio, content_type = manager.synthesize_speech("Тест речи", "ru-stub")
        self.assertTrue(audio.startswith(b"RIFF"))
        self.assertEqual(content_type, "audio/wav")

        paths = [path for _method, path, _payload in _StubKoboldHandler.requests]
        self.assertEqual(paths, [
            "/api/extra/version", "/v1/audio/voices",
            "/api/extra/transcribe", "/v1/audio/speech",
        ])
        transcribe_payload = _StubKoboldHandler.requests[2][2]
        tts_payload = _StubKoboldHandler.requests[3][2]
        self.assertEqual(transcribe_payload["langcode"], "ru")
        self.assertEqual(base64.b64decode(transcribe_payload["audio_data"]), _minimal_wav())
        self.assertEqual(tts_payload["language"], "ru")
        self.assertEqual(tts_payload["voice"], "ru-stub")


class WebVoiceProxyTests(unittest.TestCase):
    def test_voice_status_probes_local_capabilities_and_voice_list(self):
        manager = _manager()
        calls = []

        def fake_request(url, payload=None, timeout=web_app.VOICE_STATUS_TIMEOUT):
            calls.append((url, payload))
            if url.endswith("/api/extra/version"):
                return {"version": "test-build", "transcribe": True, "tts": True}
            if url.endswith("/v1/audio/voices"):
                return {"voices": [{"voice_id": "ru-test"}, "random"]}
            raise AssertionError(f"Unexpected local route: {url}")

        manager._voice_json_request = fake_request
        result = manager.voice_status()

        self.assertTrue(result["ready"])
        self.assertTrue(result["transcribe"])
        self.assertTrue(result["tts"])
        self.assertEqual(result["voices"], ["ru-test", "random"])
        self.assertEqual(result["version"], "test-build")
        self.assertTrue(all(url.startswith("http://127.0.0.1:5001/") for url, _ in calls))

    def test_russian_wav_transcription_is_forwarded_only_to_local_koboldcpp(self):
        manager = _manager()
        wav = _minimal_wav()
        seen = {}

        def fake_request(url, payload=None, timeout=web_app.VOICE_REQUEST_TIMEOUT):
            seen.update(url=url, payload=payload, timeout=timeout)
            return {"text": "Привет, локальный чат."}

        manager._voice_json_request = fake_request
        result = manager.transcribe_voice(base64.b64encode(wav).decode("ascii"))

        self.assertEqual(result["text"], "Привет, локальный чат.")
        self.assertEqual(seen["url"], "http://127.0.0.1:5001/api/extra/transcribe")
        self.assertEqual(seen["payload"]["langcode"], "ru")
        self.assertTrue(seen["payload"]["suppress_non_speech"])
        self.assertEqual(base64.b64decode(seen["payload"]["audio_data"]), wav)
        self.assertFalse(manager.voice_busy)

    def test_non_loopback_voice_endpoint_is_rejected_before_sending_audio(self):
        manager = _manager("https://example.com/v1")
        manager._voice_json_request = lambda *_args, **_kwargs: self.fail("Must not contact a remote host")
        with self.assertRaises(web_app.ModelNotReady):
            manager.transcribe_voice(base64.b64encode(_minimal_wav()).decode("ascii"))

    def test_voice_busy_lock_is_exclusive_and_visible_during_local_request(self):
        manager = _manager()
        observed = []

        def fake_request(_url, _payload=None, timeout=web_app.VOICE_REQUEST_TIMEOUT):
            observed.append(manager.voice_busy)
            with self.assertRaisesRegex(RuntimeError, "текущего запроса"):
                manager._claim_voice_operation()
            return {"text": "занятие проверено"}

        manager._voice_json_request = fake_request
        result = manager.transcribe_voice(base64.b64encode(_minimal_wav()).decode("ascii"))
        self.assertEqual(result["text"], "занятие проверено")
        self.assertEqual(observed, [True])
        self.assertFalse(manager.voice_busy)

    def test_voice_claim_rejects_concurrent_chat_translation_or_voice_work(self):
        for field in ("busy", "translation_busy", "voice_busy"):
            manager = _manager()
            setattr(manager, field, True)
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "текущего запроса"):
                manager._claim_voice_operation()
            self.assertEqual(manager.voice_busy, field == "voice_busy")

    def test_voice_redirect_handler_does_not_create_a_request_to_remote_target(self):
        handler = web_app._VoiceNoRedirectHandler()
        request = web_app.urllib.request.Request("http://127.0.0.1:5001/v1/audio/speech")
        redirect = handler.redirect_request(request, None, 307, "Temporary Redirect",
                                            Message(), "https://example.com/collect")
        self.assertIsNone(redirect)

    def test_tts_request_and_audio_response_are_proxied_through_backend(self):
        manager = _manager()
        audio = _minimal_wav() + b"\0\0"
        response = _FakeAudioResponse(audio)
        captured = {}

        def fake_urlopen(request, timeout):
            captured["url"] = request.full_url
            captured["method"] = request.method
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return response

        with patch.object(web_app, "_open_voice_api", side_effect=fake_urlopen):
            result, content_type = manager.synthesize_speech("Привет!", "ru-test")

        self.assertEqual(result, audio)
        self.assertEqual(content_type, "audio/wav")
        self.assertEqual(captured["url"], "http://127.0.0.1:5001/v1/audio/speech")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["payload"]["input"], "Привет!")
        self.assertEqual(captured["payload"]["voice"], "ru-test")
        self.assertEqual(captured["payload"]["language"], "ru")
        self.assertEqual(captured["payload"]["response_format"], "wav")
        self.assertFalse(manager.voice_busy)


class VoiceHTTPRouteTests(unittest.TestCase):
    def test_status_transcription_and_tts_routes_are_available_through_web_backend(self):
        class ManagerStub:
            def voice_status(self):
                return {"ready": True, "transcribe": True, "tts": True, "voices": ["stub"]}

            def transcribe_voice(self, audio_data):
                self.audio_data = audio_data
                return {"text": "распознано"}

            def synthesize_speech(self, text, voice=""):
                self.tts_request = (text, voice)
                return _minimal_wav(), "audio/wav"

        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager = ManagerStub()
        server.csrf_token = "test-csrf-token"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(origin + "/", timeout=3) as response:
                page = response.read().decode("utf-8")
                self.assertIn('id="voiceBtn"', page)
                self.assertIn('id="voiceStatus"', page)
                self.assertIn('<meta name="csrf-token" content="test-csrf-token">', page)
                self.assertIn("script-src 'self';", response.headers['Content-Security-Policy'])
                self.assertNotIn("'unsafe-inline'", response.headers['Content-Security-Policy'])
                self.assertNotIn("__CSRF__", page)
            for path, expected_type in (("/static/app.js", "application/javascript"), ("/static/app.css", "text/css")):
                with urllib.request.urlopen(origin + path, timeout=3) as response:
                    self.assertTrue(response.headers["Content-Type"].startswith(expected_type))
                    self.assertTrue(response.read())
            with urllib.request.urlopen(origin + "/api/voice/status", timeout=3) as response:
                self.assertTrue(json.loads(response.read().decode())["ready"])

            def post_json(path, payload):
                request = urllib.request.Request(
                    origin + path,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-CSRF-Token": server.csrf_token},
                    method="POST",
                )
                return urllib.request.urlopen(request, timeout=3)

            with post_json("/api/voice/transcribe", {"audio_data": "d2F2"}) as response:
                self.assertEqual(json.loads(response.read().decode())["text"], "распознано")
            with post_json("/api/voice/speech", {"text": "тест", "voice": "stub"}) as response:
                self.assertEqual(response.headers.get_content_type(), "audio/wav")
                self.assertTrue(response.read().startswith(b"RIFF"))
            self.assertEqual(server.manager.audio_data, "d2F2")
            self.assertEqual(server.manager.tts_request, ("тест", "stub"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class VoiceModelArgumentTests(unittest.TestCase):
    def test_tts_options_are_skipped_when_installed_help_does_not_support_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            models = root / "models" / "voice"
            models.mkdir(parents=True)
            for name in ("whisper-small-q5_1.bin", "Qwen3-TTS-0.6B-Q8_0.gguf",
                         "wavtokenizer-q8_0.gguf"):
                (models / name).write_bytes(b"stub")

            with (patch.object(pick_model, "VOICE_MODELS_DIR", models),
                  patch.object(pick_model, "VOICE_MODEL_CONFIG_FILE", root / "voice_models.conf"),
                  patch.object(pick_model, "_KOBOLD_HELP_TEXT", "--transcribemodel")):
                args, notes = pick_model.voice_model_args(port=pick_model.PRIMARY_PORT)

        self.assertIn("--transcribemodel", args)
        self.assertNotIn("--ttsmodel", args)
        self.assertNotIn("--ttswavtokenizer", args)
        self.assertTrue(any("не подтвердил поддержку --ttsmodel" in note for note in notes))

    def test_optional_models_are_added_to_primary_port_and_auto_tokenizer_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            models = root / "models" / "voice"
            models.mkdir(parents=True)
            whisper = models / "whisper-small-q5_1.bin"
            tts = models / "Qwen3-TTS-0.6B-Q8_0.gguf"
            tokenizer = models / "wavtokenizer-q8_0.gguf"
            for path in (whisper, tts, tokenizer):
                path.write_bytes(b"stub")

            with (patch.object(pick_model, "VOICE_MODELS_DIR", models),
                  patch.object(pick_model, "VOICE_MODEL_CONFIG_FILE", root / "voice_models.conf"),
                  patch.object(pick_model, "_KOBOLD_HELP_TEXT", "--transcribemodel --ttsmodel --ttswavtokenizer")):
                args, notes = pick_model.voice_model_args(port=pick_model.PRIMARY_PORT)
                reviewer_args, reviewer_notes = pick_model.voice_model_args(port=pick_model.REVIEWER_PORT)

        self.assertEqual(args[args.index("--transcribemodel") + 1], str(whisper))
        self.assertEqual(args[args.index("--ttsmodel") + 1], str(tts))
        self.assertEqual(args[args.index("--ttswavtokenizer") + 1], str(tokenizer))
        self.assertTrue(any("без --ttsgpu" in note for note in notes))
        self.assertEqual(reviewer_args, [])
        self.assertEqual(reviewer_notes, [])


if __name__ == "__main__":
    unittest.main()
