"""Session-bound Desktop Blender lifecycle tests; no Blender binary is launched."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle


class FakeManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.session = {"id": "chat-a"}
        self.busy = False
        self.translation_busy = False
        self.voice_busy = False
        self.blender_busy = False
        self.closed = False


class BlenderLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="b1-blender-lifecycle-")
        self.root = Path(self.temp.name)
        self.manager = FakeManager()
        self.lifecycle = LocalBlenderLifecycle(self.root / "desktop-data", self.manager)

    def tearDown(self):
        self.temp.cleanup()

    def test_executable_selection_is_persistent_validated_and_does_not_launch(self):
        self.assertIsNone(self.lifecycle.executable(required=False))
        with self.assertRaisesRegex(ValueError, "Выберите установленный"):
            self.lifecycle.executable()
        binary = self.root / "Blender" / "blender.exe"
        binary.parent.mkdir()
        binary.write_bytes(b"synthetic executable placeholder")

        selected = self.lifecycle.set_executable(str(binary))
        self.assertTrue(selected["configured"])
        self.assertTrue(selected["executable_exists"])
        self.assertEqual(Path(selected["executable"]), binary.resolve())
        self.assertEqual(json.loads(self.lifecycle.config_file.read_text(encoding="utf-8")),
                         {"executable": str(binary.resolve())})
        self.assertEqual(self.lifecycle.executable(), binary.resolve())

        another = LocalBlenderLifecycle(self.root / "desktop-data", self.manager)
        status = another.status("chat-a")
        self.assertEqual(status["executable"], str(binary.resolve()))
        self.assertFalse(status["busy"])
        self.assertFalse(status["version_probe_performed"])

        for invalid in ("relative/blender.exe", str(binary.parent / "not-blender.exe"),
                        str(self.root / "missing" / "blender.exe"), "x" * 4001):
            with self.subTest(invalid=invalid[:50]), self.assertRaises(ValueError):
                self.lifecycle.set_executable(invalid)

        self.assertFalse(self.lifecycle.set_executable("")["configured"])
        self.assertIsNone(self.lifecycle.executable(required=False))
        self.assertFalse(self.lifecycle.status("chat-a")["configured"])

    def test_render_settings_are_separate_validated_and_persisted_atomically(self):
        import blender_tools
        defaults = blender_tools.normalize_render_settings(blender_tools.DEFAULT_RENDER_SETTINGS)
        self.assertEqual(self.lifecycle.status('chat-a')['render_settings'], defaults)
        custom = {
            'preview': {'width':640, 'height':360, 'resolution_percentage':80,
                        'samples':24, 'denoise':True, 'device':'CPU', 'time_limit_seconds':345},
            'final': {'width':1280, 'height':720, 'resolution_percentage':100,
                      'samples':96, 'denoise':False, 'device':'GPU', 'time_limit_seconds':900},
        }
        saved = self.lifecycle.set_render_settings(custom)
        self.assertEqual(saved, custom)
        self.assertEqual(json.loads(self.lifecycle.settings_file.read_text(encoding='utf-8')), custom)
        restarted = LocalBlenderLifecycle(self.root / 'desktop-data', self.manager)
        status = restarted.status('chat-a')
        self.assertEqual(status['render_settings'], custom)
        self.assertFalse(status['render_settings_invalid'])
        self.assertFalse(status['executable_exists'])

        for invalid in (
            {'preview': {'width':8192}},
            {'final': {'width':8192, 'height':8192}},
            {'final': {'device':'accelerator'}},
            {'final': {'samples':True}},
            {'preview': {'time_limit_seconds':14}},
            {'preview': {'unknown_setting':1}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                restarted.set_render_settings(invalid)
        self.assertEqual(restarted.render_settings(), custom, 'invalid input must not overwrite saved settings')

    @unittest.skipIf(os.name == 'nt', 'symlink test')
    def test_render_settings_refuse_symlink_destination(self):
        outside = self.root / 'outside.json'
        outside.write_text('{"sentinel":true}', encoding='utf-8')
        self.lifecycle.data_dir.mkdir(parents=True)
        self.lifecycle.settings_file.symlink_to(outside)
        with self.assertRaises(OSError):
            self.lifecycle.set_render_settings({'preview':{'width':640}})
        self.assertEqual(outside.read_text(encoding='utf-8'), '{"sentinel":true}')

    def test_optional_operations_remain_available_if_saved_executable_is_invalid(self):
        self.lifecycle.config_file.parent.mkdir(parents=True)
        self.lifecycle.config_file.write_text("not json", encoding="utf-8")
        self.assertIsNone(self.lifecycle.executable(required=False))
        with self.assertRaisesRegex(ValueError, "путь Blender недоступен"):
            self.lifecycle.executable(required=True)
        status = self.lifecycle.status("chat-a")
        self.assertTrue(status["configuration_invalid"])

    def test_start_requires_free_current_session_and_stop_is_session_bound(self):
        entered = threading.Event()
        saw_cancel = threading.Event()

        def execute(_plan, _workspace, _exe, cancel, _kill_tree, timeout=1800):
            entered.set()
            deadline = time.monotonic() + 3
            while not cancel() and time.monotonic() < deadline:
                time.sleep(0.005)
            if cancel():
                saw_cancel.set()
                return "cancel observed"
            raise AssertionError("test cancellation was not requested")

        with self.assertRaises(ValueError):
            self.lifecycle.start("chat-b", self.root, {"action": "inspect"}, None, execute, lambda _: None)
        self.manager.translation_busy = True
        with self.assertRaises(RuntimeError):
            self.lifecycle.start("chat-a", self.root, {"action": "inspect"}, None, execute, lambda _: None)
        self.manager.translation_busy = False

        job = self.lifecycle.start("chat-a", self.root, {"action": "inspect"}, None, execute, lambda _: None)
        self.assertTrue(entered.wait(2))
        self.assertTrue(self.manager.blender_busy)
        with self.assertRaises(RuntimeError):
            self.lifecycle.start("chat-a", self.root, {"action": "versions"}, None, execute, lambda _: None)
        with self.manager.lock:
            self.manager.session["id"] = "chat-b"
        with self.assertRaises(ValueError):
            self.lifecycle.stop("chat-b", job["job_id"])
        with self.manager.lock:
            self.manager.session["id"] = "chat-a"
        stopped = self.lifecycle.stop("chat-a", job["job_id"])
        self.assertEqual(stopped["status"], "cancellation_requested")
        worker = self.lifecycle._worker
        self.assertIsNotNone(worker)
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertTrue(saw_cancel.is_set())
        self.assertFalse(self.manager.blender_busy)
        self.assertEqual(self.lifecycle.status("chat-a")["job"]["status"], "cancelled")
        with self.assertRaises(ValueError):
            self.lifecycle.stop("chat-a", job["job_id"])

    def test_desktop_close_signals_cancellation_and_joins_owned_worker(self):
        entered = threading.Event()
        cancelled = threading.Event()

        def execute(_plan, _workspace, _exe, cancel, _kill_tree, timeout=1800):
            entered.set()
            while not cancel():
                time.sleep(0.005)
            cancelled.set()
            return "stopped on close"

        self.lifecycle.start("chat-a", self.root, {"action": "render"}, Path("blender.exe"),
                             execute, lambda _proc: None)
        self.assertTrue(entered.wait(2))
        worker = self.lifecycle._worker
        self.lifecycle.close()
        self.assertTrue(cancelled.is_set())
        self.assertFalse(worker.is_alive(), "Desktop close must not detach its owned Blender worker")
        self.assertFalse(self.manager.blender_busy)
        self.assertEqual(self.lifecycle.status("chat-a")["job"]["status"], "cancelled")

    def test_worker_error_releases_busy_gate_and_hides_exception_details(self):
        entered = threading.Event()
        release = threading.Event()

        def execute(*_args, **_kwargs):
            entered.set()
            release.wait(2)
            raise OSError("private path should not be returned")

        job = self.lifecycle.start("chat-a", self.root, {"action": "versions"}, None,
                                   execute, lambda _proc: None)
        worker = self.lifecycle._worker
        self.assertTrue(entered.wait(2))
        release.set()
        worker.join(2)
        status = self.lifecycle.status("chat-a")["job"]
        self.assertEqual(status["id"], job["job_id"])
        self.assertEqual(status["status"], "error")
        self.assertIn("OSError", status["result"])
        self.assertNotIn("private path", status["result"])
        self.assertFalse(self.manager.blender_busy)

    def test_thread_start_failure_rolls_back_busy_state(self):
        with mock.patch("threading.Thread.start", side_effect=RuntimeError("cannot start thread")):
            with self.assertRaisesRegex(RuntimeError, "cannot start thread"):
                self.lifecycle.start("chat-a", self.root, {"action": "versions"}, None,
                                     lambda *_args, **_kwargs: "unused", lambda _proc: None)
        self.assertFalse(self.manager.blender_busy)
        self.assertIsNone(self.lifecycle._worker)
        self.assertIsNone(self.lifecycle._cancel)


if __name__ == "__main__":
    unittest.main()
