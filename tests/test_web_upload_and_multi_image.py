import base64
import json
import os
import urllib.error
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import agent
import web_app


PNG_A = b"\x89PNG\r\n\x1a\n" + b"first-image"
PNG_B = b"\x89PNG\r\n\x1a\n" + b"second-image"


def manager_for_test(workspace: Path):
    manager = object.__new__(web_app.WebManager)
    manager.lock = threading.RLock()
    manager.session = {
        "id": "web-upload-test",
        "cwd": str(workspace),
        "messages": [{"role": "system", "content": "system"}],
        "ui_details": [],
        "uploaded_files": [],
    }
    manager.busy = False
    manager.translation_busy = False
    manager.closed = False
    manager.shutdown_requested = False
    manager.model = "test-model"
    manager.model_readiness = lambda: {"ready": True, "message": "ready"}
    manager._publish = lambda *_args, **_kwargs: None
    return manager


def multipart_body(boundary: str, files: list[tuple[str, bytes, str]]) -> bytes:
    chunks = []
    for name, data, mime in files:
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            data,
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks)


class WebUploadAndMultiImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / "chat-workspace"
        self.workspace.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_uploaded_file_paths_persist_even_before_first_user_message(self):
        manager = manager_for_test(self.workspace)
        manager.session["uploaded_files"] = [{
            "name": "notes.txt",
            "full_path": str((self.workspace / "notes.txt").resolve()),
            "relative_path": "notes.txt",
            "size": 5,
            "mime_type": None,
        }]
        chat_dir = self.root / "chats"
        chat_dir.mkdir()
        with mock.patch.object(agent, "chat_dir", return_value=chat_dir):
            self.assertTrue(agent.save_session(manager.session))
        saved = json.loads((chat_dir / "web-upload-test.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["uploaded_files"], manager.session["uploaded_files"])

    def test_state_payload_exposes_every_uploaded_file_path(self):
        manager = manager_for_test(self.workspace)
        manager.session["uploaded_files"] = [
            {"name": "photo.png", "full_path": str((self.workspace / "photo.png").resolve())},
            {"name": "report.txt", "full_path": str((self.workspace / "report.txt").resolve())},
        ]
        with mock.patch.object(agent, "list_sessions", return_value=[]), \
             mock.patch.object(agent, "workspace_size_bytes", return_value=0), \
             mock.patch.object(agent, "workspace_size_level", return_value="ok"), \
             mock.patch.object(agent, "is_vision_enabled", return_value=False):
            payload = manager.state_payload()
        self.assertEqual([item["full_path"] for item in payload["uploaded_files"]], [
            str((self.workspace / "photo.png").resolve()),
            str((self.workspace / "report.txt").resolve()),
        ])

    def test_filename_sanitizer_discards_client_directories_and_reserved_names(self):
        self.assertEqual(web_app._safe_upload_filename(r"C:\Users\Ada\Pictures\cat.png"), "cat.png")
        self.assertEqual(web_app._safe_upload_filename("../../escape.txt"), "escape.txt")
        self.assertEqual(web_app._safe_upload_filename("CON.txt"), "_CON.txt")
        self.assertEqual(web_app._safe_upload_filename("../.."), "uploaded-file")

    def test_multipart_parser_keeps_binary_payloads_and_enforces_upload_limits(self):
        boundary = "----WebKitFormBoundaryabc123"
        body = multipart_body(boundary, [("photo.png", PNG_A, "image/png"), ("notes.bin", b"\x00\xff", "application/octet-stream")])
        parsed = web_app._parse_multipart_uploads(f"multipart/form-data; boundary={boundary}", body)
        self.assertEqual(parsed, [{"name": "photo.png", "data": PNG_A}, {"name": "notes.bin", "data": b"\x00\xff"}])
        with mock.patch.object(web_app, "MAX_UPLOAD_FILE_BYTES", 4):
            with self.assertRaisesRegex(ValueError, "25 МБ"):
                web_app._parse_multipart_uploads(
                    f"multipart/form-data; boundary={boundary}",
                    multipart_body(boundary, [("big.bin", b"12345", "application/octet-stream")]),
                )
        with mock.patch.object(web_app, "MAX_UPLOAD_BATCH_BYTES", 3):
            with self.assertRaisesRegex(ValueError, "100 МБ"):
                web_app._parse_multipart_uploads(
                    f"multipart/form-data; boundary={boundary}",
                    multipart_body(boundary, [("one.bin", b"12", "application/octet-stream"),
                                              ("two.bin", b"34", "application/octet-stream")]),
                )
        with mock.patch.object(web_app, "MAX_UPLOAD_FILES", 1):
            with self.assertRaisesRegex(ValueError, "не более 1 файлов"):
                web_app._parse_multipart_uploads(
                    f"multipart/form-data; boundary={boundary}",
                    multipart_body(boundary, [("one.bin", b"1", "application/octet-stream"),
                                              ("two.bin", b"2", "application/octet-stream")]),
                )
        with self.assertRaisesRegex(ValueError, "multipart/form-data"):
            web_app._parse_multipart_uploads("application/json", b"{}")

    def test_desktop_upload_rejects_stale_session_before_writing(self):
        manager = manager_for_test(self.workspace)
        with mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
             mock.patch.object(agent, "save_session", return_value=True):
            with self.assertRaisesRegex(ValueError, "сессия изменилась"):
                manager.upload_files([{"name": "stale.txt", "data": b"no"}], expected_session_id="another")
            self.assertFalse((self.workspace / "stale.txt").exists())
            result = manager.upload_files([{"name": "ok.txt", "data": b"ok"}], expected_session_id="web-upload-test")
            self.assertEqual(result["session_id"], "web-upload-test")
            self.assertEqual((self.workspace / "ok.txt").read_bytes(), b"ok")

    def test_uploads_are_saved_to_active_workspace_without_overwriting_existing_files(self):
        manager = manager_for_test(self.workspace)
        existing = self.workspace / "notes.txt"
        existing.write_bytes(b"keep this")
        with mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
             mock.patch.object(agent, "save_session", return_value=True):
            result = manager.upload_files([
                {"name": r"C:\Users\Ada\Pictures\photo.png", "data": PNG_A},
                {"name": "photo.png", "data": PNG_B},
                {"name": "notes.txt", "data": b"new notes"},
                {"name": "CON.txt", "data": b"device-name-safe"},
                {"name": "..\\..\\outside.dat", "data": b"inside only"},
            ])
        self.assertTrue(result["ok"])
        self.assertEqual(result["session_id"], "web-upload-test")
        self.assertEqual([item["stored_name"] for item in result["files"]], [
            "photo.png", "photo (2).png", "notes (2).txt", "_CON.txt", "outside.dat",
        ])
        self.assertEqual((self.workspace / "photo.png").read_bytes(), PNG_A)
        self.assertEqual((self.workspace / "photo (2).png").read_bytes(), PNG_B)
        self.assertEqual((self.workspace / "notes.txt").read_bytes(), b"keep this")
        self.assertEqual((self.workspace / "notes (2).txt").read_bytes(), b"new notes")
        self.assertEqual((self.workspace / "_CON.txt").read_bytes(), b"device-name-safe")
        self.assertFalse((self.root / "outside.dat").exists())
        self.assertEqual(result["files"][0]["mime_type"], "image/png")
        self.assertIsNone(result["files"][2]["mime_type"])
        self.assertEqual(result["files"][0]["full_path"], str((self.workspace / "photo.png").resolve()))
        self.assertEqual(result["files"][0]["path"], result["files"][0]["full_path"])
        self.assertEqual(result["files"][0]["relative_path"], "photo.png")
        self.assertTrue(result["session_metadata_saved"])
        self.assertEqual(len(manager.session["uploaded_files"]), 5)
        self.assertEqual(manager.session["uploaded_files"][2]["name"], "notes (2).txt")
        self.assertEqual(manager.session["uploaded_files"][2]["full_path"], str((self.workspace / "notes (2).txt").resolve()))

    def test_upload_rejected_during_agent_turn_and_for_oversized_batch(self):
        manager = manager_for_test(self.workspace)
        manager.busy = True
        with self.assertRaisesRegex(RuntimeError, "завершения"):
            manager.upload_files([{"name": "x.txt", "data": b"x"}])
        manager.busy = False
        with self.assertRaisesRegex(ValueError, "25 МБ"):
            manager.upload_files([{"name": "x.bin", "data": b"x" * (web_app.MAX_UPLOAD_FILE_BYTES + 1)}])

    def test_desktop_upload_enforces_file_count_and_batch_bytes_before_writing(self):
        manager = manager_for_test(self.workspace)
        with mock.patch.object(web_app, "MAX_UPLOAD_FILES", 2):
            with self.assertRaisesRegex(ValueError, "не более 2 файлов"):
                manager.upload_files([
                    {"name": "one.txt", "data": b"1"},
                    {"name": "two.txt", "data": b"2"},
                    {"name": "three.txt", "data": b"3"},
                ])
        with mock.patch.object(web_app, "MAX_UPLOAD_FILE_BYTES", 10), \
             mock.patch.object(web_app, "MAX_UPLOAD_BATCH_BYTES", 5):
            with self.assertRaisesRegex(ValueError, "100 МБ"):
                manager.upload_files([
                    {"name": "one.txt", "data": b"123"},
                    {"name": "two.txt", "data": b"456"},
                ])
        self.assertEqual(list(self.workspace.iterdir()), [], "invalid uploads must be rejected before writing any files")

    def test_http_upload_route_accepts_browser_multipart_and_saves_files(self):
        manager = manager_for_test(self.workspace)
        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager, server.csrf_token = manager, "upload-test-csrf"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        boundary = "----WebKitFormBoundaryupload"
        body = multipart_body(boundary, [("picture.png", PNG_A, "image/png"), ("report.txt", b"hello", "text/plain")])
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/upload",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "X-CSRF-Token": server.csrf_token,
                "Origin": f"http://127.0.0.1:{server.server_port}",
            },
            method="POST",
        )
        try:
            with mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
                 mock.patch.object(agent, "save_session", return_value=True):
                with urllib.request.urlopen(request, timeout=3) as response:
                    result = json.loads(response.read().decode("utf-8"))
            self.assertTrue(result["ok"])
            self.assertEqual([item["stored_name"] for item in result["files"]], ["picture.png", "report.txt"])
            self.assertEqual(result["files"][0]["full_path"], str((self.workspace / "picture.png").resolve()))
            self.assertEqual(result["files"][1]["full_path"], str((self.workspace / "report.txt").resolve()))
            self.assertEqual((self.workspace / "picture.png").read_bytes(), PNG_A)
            self.assertEqual((self.workspace / "report.txt").read_bytes(), b"hello")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_desktop_http_upload_rejects_stale_identity_and_keeps_old_web(self):
        manager = manager_for_test(self.workspace)
        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager, server.csrf_token = manager, "desktop-upload-csrf"
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        boundary = "----DesktopBoundary"
        body = multipart_body(boundary, [("picture.png", PNG_A, "image/png")])
        def request(sid):
            return urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/b1-upload", data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}",
                         "X-CSRF-Token": server.csrf_token, "X-Desktop-Session": sid,
                         "Origin": f"http://127.0.0.1:{server.server_port}"}, method="POST")
        try:
            with mock.patch.dict(os.environ, {"AI_DESKTOP_B1":"1"}), \
                 mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
                 mock.patch.object(agent, "save_session", return_value=True):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request('stale'), timeout=3)
                self.assertEqual(caught.exception.code, 400)
                self.assertFalse((self.workspace / 'picture.png').exists())
                with urllib.request.urlopen(request('web-upload-test'), timeout=3) as response:
                    self.assertEqual(json.load(response)['session_id'], 'web-upload-test')
                self.assertEqual((self.workspace / 'picture.png').read_bytes(), PNG_A)
        finally:
            server.shutdown(); server.server_close(); thread.join(2)

    def test_send_accepts_multiple_images_with_verified_full_paths_in_model_context(self):
        manager = manager_for_test(self.workspace)
        paths = [self.workspace / "one.png", self.workspace / "two.png"]
        for path, data in zip(paths, (PNG_A, PNG_B)):
            path.write_bytes(data)
        report_path = self.workspace / "report.txt"
        report_path.write_text("also attached", encoding="utf-8")
        full_paths = [str(path.resolve()) for path in paths]
        report_full_path = str(report_path.resolve())
        encoded = [base64.b64encode(data).decode("ascii") for data in (PNG_A, PNG_B)]

        class DummyThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

        with mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
             mock.patch.object(agent, "save_session", return_value=True), \
             mock.patch.object(agent, "_set_agent_activity"), \
             mock.patch.object(web_app.threading, "Thread", DummyThread):
            result = manager.send("Compare these photos.", images=[
                {"name": "one.png", "full_path": full_paths[0], "type": "image/png", "data": encoded[0]},
                {"name": "two.png", "full_path": full_paths[1], "type": "image/png", "data": encoded[1]},
            ], attachments=[
                {"name": "one.png", "full_path": full_paths[0]},
                {"name": "report.txt", "full_path": report_full_path},
                {"name": "two.png", "full_path": full_paths[1]},
            ])
        self.assertEqual(result["session_id"], "web-upload-test")
        message = manager.session["messages"][-1]
        expected_text = (
            "Compare these photos.\n\n"
            "Вложения сохранены в рабочей папке активного чата. "
            "Фактическое имя и полный путь каждого файла (в порядке очереди):\n"
            f"1. Имя: {json.dumps('one.png', ensure_ascii=False)}; полный путь: {json.dumps(full_paths[0], ensure_ascii=False)}\n"
            f"2. Имя: {json.dumps('report.txt', ensure_ascii=False)}; полный путь: {json.dumps(report_full_path, ensure_ascii=False)}\n"
            f"3. Имя: {json.dumps('two.png', ensure_ascii=False)}; полный путь: {json.dumps(full_paths[1], ensure_ascii=False)}"
        )
        self.assertEqual(message["content"][0], {"type": "text", "text": expected_text})
        self.assertEqual(len([part for part in message["content"] if part.get("type") == "image_url"]), 2)
        recovered = [base64.b64decode(part["image_url"]["url"].split(",", 1)[1])
                     for part in message["content"] if part.get("type") == "image_url"]
        self.assertEqual(recovered, [PNG_A, PNG_B])
        visible = web_app._history_for_ui(manager.session)
        self.assertEqual(visible[0]["image_count"], 2)
        self.assertTrue(visible[0]["has_image"])
        self.assertEqual(visible[0]["content"], expected_text)

    def test_send_rejects_partial_or_out_of_workspace_image_paths(self):
        manager = manager_for_test(self.workspace)
        encoded = base64.b64encode(PNG_A).decode("ascii")
        outside = self.root / "outside.png"
        outside.write_bytes(PNG_A)
        inside = self.workspace / "inside.png"
        inside.write_bytes(PNG_A)
        base = {"name": "inside.png", "type": "image/png", "data": encoded}
        with mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace):
            with self.assertRaisesRegex(ValueError, "каждого прикреплённого"):
                manager.send("Review", images=[{**base, "full_path": str(inside.resolve())}, base])
            with self.assertRaisesRegex(ValueError, "рабочей папке активного чата"):
                manager.send("Review", images=[{**base, "full_path": str(outside.resolve())}])
            with self.assertRaisesRegex(ValueError, "рабочей папке активного чата"):
                manager.send("Review", attachments=[{"name": "outside.png", "full_path": str(outside.resolve())}])
            with self.assertRaisesRegex(ValueError, "Фактическое имя файла"):
                manager.send("Review", attachments=[{"name": "wrong.txt", "full_path": str(inside.resolve())}])

    def test_send_includes_non_image_files_with_actual_names_and_full_paths(self):
        manager = manager_for_test(self.workspace)
        report = self.workspace / "final report (2).txt"
        report.write_text("summary", encoding="utf-8")
        full_path = str(report.resolve())

        class DummyThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

        with mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
             mock.patch.object(agent, "save_session", return_value=True), \
             mock.patch.object(agent, "_set_agent_activity"), \
             mock.patch.object(web_app.threading, "Thread", DummyThread):
            manager.send("Summarize this file.", attachments=[{"name": report.name, "full_path": full_path}])
        content = manager.session["messages"][-1]["content"]
        self.assertIsInstance(content, str)
        self.assertIn(f"Имя: {json.dumps(report.name, ensure_ascii=False)}", content)
        self.assertIn(f"полный путь: {json.dumps(full_path, ensure_ascii=False)}", content)
        self.assertEqual(web_app._history_for_ui(manager.session)[0]["image_count"], 0)

    def test_send_multi_image_limits_and_mime_sniffing_are_enforced(self):
        manager = manager_for_test(self.workspace)
        fake_images = [{"type": "image/png", "data": ""} for _ in range(web_app.MAX_CHAT_IMAGES + 1)]
        with self.assertRaisesRegex(ValueError, "не более"):
            manager.send("too many", images=fake_images)
        bad = {"type": "image/png", "data": base64.b64encode(b"not an image").decode("ascii")}
        with self.assertRaisesRegex(ValueError, "не распознано"):
            manager.send("bad", images=[bad])

    def test_http_send_route_passes_the_images_array(self):
        captured = {}

        class CapturingManager:
            def send(self, text, image=None, images=None, attachments=None):
                captured.update({"text": text, "image": image, "images": images, "attachments": attachments})
                return {"ok": True, "session_id": "route-test"}

        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager, server.csrf_token = CapturingManager(), "send-test-csrf"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        data = {"text": "Review these", "images": [
            {"name": "one.png", "full_path": "/tmp/work/one.png", "type": "image/png", "data": "abc"},
            {"name": "two.png", "full_path": "/tmp/work/two.png", "type": "image/png", "data": "def"},
        ], "attachments": [
            {"name": "one.png", "full_path": "/tmp/work/one.png"},
            {"name": "notes.txt", "full_path": "/tmp/work/notes.txt"},
        ]}
        body = json.dumps(data).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/send",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-CSRF-Token": server.csrf_token,
                "Origin": f"http://127.0.0.1:{server.server_port}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                result = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 202)
            self.assertTrue(result["ok"])
            self.assertEqual(captured["text"], "Review these")
            self.assertIsNone(captured["image"])
            self.assertEqual(len(captured["images"]), 2)
            self.assertEqual([item["full_path"] for item in captured["images"]], [
                "/tmp/work/one.png", "/tmp/work/two.png",
            ])
            self.assertEqual([item["name"] for item in captured["attachments"]], ["one.png", "notes.txt"])
            self.assertEqual([item["full_path"] for item in captured["attachments"]], [
                "/tmp/work/one.png", "/tmp/work/notes.txt",
            ])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


if __name__ == "__main__":
    unittest.main()
