import json
import os
import select
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import agent
import web_app


def manager_for_test():
    manager = object.__new__(web_app.WebManager)
    manager.permission_condition = threading.Condition()
    manager.pending_permissions = {}
    manager.shutdown_requested = False
    manager.closed = False
    manager.lock = threading.RLock()
    manager.busy = True
    manager.active_request = ('test-session', 'test-request')
    manager.hub = web_app.EventHub()
    manager.collected = []
    manager.request_published = threading.Event()

    def publish(kind, **data):
        manager.collected.append({"type": kind, **data})
        if kind == "permission_request":
            manager.request_published.set()
    manager._publish = publish
    return manager


def analysis():
    return {"klass": "exec", "parts": [("python example.py", "python", "exec", "script")],
            "sensitive": [], "danger_reasons": [], "external_write_requires_once": True,
            "external_write_targets": []}


def start_request(manager):
    outcome = {}
    def ask():
        with agent.web_request_scope(manager.active_request):
            outcome["choice"] = manager.ask_permission("python example.py", analysis(), "script")
    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    if not manager.request_published.wait(2):
        raise AssertionError("permission event was not published")
    request = next(item for item in manager.collected if item["type"] == "permission_request")
    return worker, outcome, request


class PermissionTimeoutTests(unittest.TestCase):
    def test_default_is_thirty_minutes_not_command_execution_limit(self):
        self.assertEqual(agent.PERMISSION_TIMEOUT_SECONDS, 1800)
        self.assertNotEqual(agent.PERMISSION_TIMEOUT_SECONDS, agent.TEST_TIMEOUT)

    def test_web_expiration_is_distinct_and_publishes_matching_close(self):
        manager = manager_for_test()
        with mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 0.08), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
            worker, result, request = start_request(manager)
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result["choice"], "timeout")
            self.assertEqual(request["choices"], ["y", "n", "d"])
            self.assertFalse(manager.resolve_permission(request["id"], "y"))
            self.assertEqual(manager.pending_permissions, {})
        closed = [item for item in manager.collected if item["type"] == "permission_closed"]
        self.assertEqual(closed, [{"type": "permission_closed", "id": request["id"], "reason": "timed_out", "approved": False, "session_id": "test-session", "request_id": "test-request"}])

    def test_late_click_is_rejected_even_before_waiting_worker_cleans_up(self):
        manager = manager_for_test()
        with mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 0.07), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
            worker, result, request = start_request(manager)
            with manager.permission_condition:
                # Hold the lock so the worker cannot remove the item at the deadline.
                time.sleep(0.1)
                self.assertIn(request["id"], manager.pending_permissions)
                self.assertFalse(manager.resolve_permission(request["id"], "y"))
                self.assertEqual(manager.pending_permissions[request["id"]]["choice"], "timeout")
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result["choice"], "timeout")

    def test_first_timely_response_wins_and_cannot_be_changed(self):
        manager = manager_for_test()
        with mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 1), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
            worker, result, request = start_request(manager)
            with manager.permission_condition:
                self.assertFalse(manager.resolve_permission(request["id"], "a"))
                self.assertTrue(manager.resolve_permission(request["id"], "y"))
                self.assertFalse(manager.resolve_permission(request["id"], "n"))
            worker.join(2)
            self.assertEqual(result["choice"], "y")
        self.assertEqual(manager.collected[-1]["reason"], "resolved")

    def test_stop_cancels_instead_of_approving(self):
        manager = manager_for_test()
        with mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
             mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}), \
             mock.patch.object(agent, "_restart_requested", return_value=False):
            worker, result, request = start_request(manager)
            self.assertTrue(manager.request_stop())
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result["choice"], "cancelled")
            self.assertFalse(manager.resolve_permission(request["id"], "y"))
        closed = [e for e in manager.collected if e["type"] == "permission_closed"]
        self.assertEqual(closed[-1]["reason"], "cancelled")

    def test_late_b1_permission_response_is_rejected_without_approving(self):
        manager = manager_for_test()
        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager = manager
        server.csrf_token = "test-csrf-token"
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        port = server.server_port
        try:
            with mock.patch.dict(os.environ, {"AI_DESKTOP_B1": "1"}), \
                 mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 0.06), \
                 mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
                worker, outcome, request = start_request(manager)
                worker.join(2)
                self.assertEqual(outcome["choice"], "timeout")
                body = json.dumps({"action": "permission", "request_id": "test-request",
                                   "permission_id": request["id"], "choice": "y"}).encode()
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/b1", data=body,
                    headers={"Content-Type": "application/json", "X-CSRF-Token": server.csrf_token,
                             "Origin": f"http://127.0.0.1:{port}"}, method="POST")
                with urllib.request.urlopen(req, timeout=2) as response:
                    self.assertEqual(response.status, 200)
                    result = json.load(response)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "stale_permission")
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(2)

    def test_timely_b1_permission_approval_is_single_use(self):
        manager = manager_for_test()
        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager, server.csrf_token = manager, "test-csrf-token"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        try:
            with mock.patch.dict(os.environ, {"AI_DESKTOP_B1": "1"}), \
                 mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 1), \
                 mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
                worker, outcome, permission = start_request(manager)
                body = json.dumps({"action": "permission", "request_id": "test-request",
                                   "permission_id": permission["id"], "choice": "y"}).encode()

                def request():
                    return urllib.request.Request(f"http://127.0.0.1:{port}/api/b1", data=body,
                        headers={"Content-Type": "application/json", "X-CSRF-Token": server.csrf_token,
                                 "Origin": f"http://127.0.0.1:{port}"}, method="POST")

                with urllib.request.urlopen(request(), timeout=2) as response:
                    self.assertEqual(response.status, 200)
                    first = json.load(response)
                self.assertTrue(first["ok"])
                worker.join(2)
                self.assertEqual(outcome["choice"], "y")
                with urllib.request.urlopen(request(), timeout=2) as response:
                    second = json.load(response)
                self.assertFalse(second["ok"])
                self.assertEqual(second["error"]["code"], "stale_permission")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_web_handler_timeout_maps_to_agent_timeout_and_unknown_is_not_yes(self):
        with mock.patch.object(agent, "WEB_MODE", True), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
             mock.patch.object(agent, "WEB_PERMISSION_HANDLER", return_value="timeout"):
            self.assertEqual(agent.ask_permission("python example.py", analysis(), "script"), "timed_out")
        ordinary = dict(analysis(), klass="write", external_write_requires_once=False)
        for value in ("", "unexpected", None):
            with self.subTest(value=value), mock.patch.object(agent, "WEB_MODE", True), \
                 mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
                 mock.patch.object(agent, "WEB_PERMISSION_HANDLER", return_value=value):
                self.assertNotEqual(agent.ask_permission("x", ordinary, "reason"), "allowed")

    def test_timed_out_command_and_tests_never_run_or_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(agent, "_load_policy", return_value={"allow": ["class:exec"], "ask": [], "deny": []}), \
                 mock.patch.object(agent, "ask_permission", return_value="timed_out"), \
                 mock.patch.object(agent, "_run_live") as run, \
                 mock.patch.object(agent, "_snapshot_before") as snapshot, \
                 mock.patch.object(agent, "_detect_test_cmd", return_value="python -m pytest"), \
                 mock.patch.object(agent.subprocess, "run") as tests:
                result = agent.tool_run_command("python example.py", yolo=True, workspace_dir=root)
                test_result = agent.tool_run_tests(str(root), yolo=True, workspace_dir=root)
            self.assertIn("не ответил", result)
            self.assertIn("НЕ выполнена", result)
            self.assertNotIn("ОТКЛОНИЛ", result)
            self.assertIn("не ответил", test_result)
            self.assertIn("НЕ запущены", test_result)
            run.assert_not_called()
            snapshot.assert_not_called()
            tests.assert_not_called()

    def test_full_web_permission_timeout_path_never_starts_shell(self):
        manager = manager_for_test()
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 0.07), \
             mock.patch.object(agent, "WEB_MODE", True), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
             mock.patch.object(agent, "WEB_PERMISSION_HANDLER", side_effect=manager.ask_permission), \
             mock.patch.object(agent, "_load_policy", return_value={"allow": [], "ask": [], "deny": []}), \
             mock.patch.object(agent, "_run_live") as shell, \
             agent.web_request_scope(manager.active_request):
            result = agent.tool_run_command("python example.py", False, workspace_dir=Path(tmp))
        self.assertIn("ТАЙМ-АУТ", result)
        self.assertIn("не ответил", result)
        self.assertIn("НЕ выполнена", result)
        shell.assert_not_called()
        self.assertEqual([x["type"] for x in manager.collected], ["permission_request", "permission_closed"])
        self.assertEqual(manager.collected[-1]["reason"], "timed_out")

    def test_time_out_is_passed_to_model_and_a_different_safe_action_can_follow(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            seen = []
            replies = [
                '<tool>{"name":"run_command","args":{"command":"python task.py"}}</tool>',
                '<tool>{"name":"write_file","args":{"path":"result.txt","content":"alternative"}}</tool>',
                'Готово без запуска скрипта.',
            ]
            def model(_url, _model, messages, *args, **kwargs):
                seen.append(messages[-1].get("content", ""))
                return replies.pop(0)
            messages = [{"role": "system", "content": "test"}, {"role": "user", "content": "Сделай result.txt"}]
            with mock.patch.object(agent, "WEB_MODE", False), \
                 mock.patch.object(agent, "_restart_requested", return_value=False), \
                 mock.patch.object(agent, "_load_policy", return_value={"allow": [], "ask": [], "deny": []}), \
                 mock.patch.object(agent, "ask_permission", return_value="timed_out") as ask, \
                 mock.patch.object(agent, "_run_live") as run, \
                 mock.patch.object(agent, "call_model", side_effect=model), \
                 mock.patch.object(agent, "_compact_history", return_value=0), \
                 mock.patch.object(agent, "_auto_compact", return_value=""), \
                 mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}), \
                 mock.patch.object(agent, "INJECT", {"buf": bytearray(), "queue": [], "cut": False, "was_cut": False, "after_cr": False}):
                agent.chat_turn("unused", "fake-model", messages, False, workspace)
            self.assertIn("не ответил", str(seen[1]))
            self.assertIn("НЕ выполнена", str(seen[1]))
            self.assertEqual((workspace / "result.txt").read_text(encoding="utf-8"), "alternative")
            ask.assert_called_once()
            run.assert_not_called()
            self.assertEqual(messages[-1]["content"], "Готово без запуска скрипта.")

    def test_web_turn_end_to_end_expires_then_writes_alternative(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            replies = [
                '<tool>{"name":"run_command","args":{"command":"python task.py"}}</tool>',
                '<tool>{"name":"write_file","args":{"path":"result.txt","content":"alternative"}}</tool>',
                'Готово без запуска скрипта.',
            ]
            observed = []
            def fake_model(_url, _model, messages, *args, **kwargs):
                observed.append(str(messages[-1].get("content", "")))
                return replies.pop(0)
            with mock.patch.dict(os.environ, {"AI_CHAT_DIR": str(root / "chats")}), \
                 mock.patch.object(agent, "AGENT_WORKSPACE_DIR", root / "workspaces"), \
                 mock.patch.object(agent, "PERMISSION_TIMEOUT_SECONDS", 0.1), \
                 mock.patch.object(agent, "WEB_MODE", False), \
                 mock.patch.object(agent, "WEB_EVENT_HOOK", None), \
                 mock.patch.object(agent, "WEB_PERMISSION_HANDLER", None), \
                 mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
                 mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}), \
                 mock.patch.object(agent, "INJECT", {"buf": bytearray(), "queue": [], "cut": False, "was_cut": False, "after_cr": False}), \
                 mock.patch.object(agent, "RUNTIME", {}), \
                 mock.patch.object(agent, "_restart_requested", return_value=False), \
                 mock.patch.object(agent, "_set_agent_activity"), \
                 mock.patch.object(agent, "_load_policy", return_value={"allow": [], "ask": [], "deny": []}), \
                 mock.patch.object(agent, "_run_live") as shell, \
                 mock.patch.object(agent, "call_model", side_effect=fake_model), \
                 mock.patch.object(agent, "_compact_history", return_value=0), \
                 mock.patch.object(agent, "_auto_compact", return_value=""):
                manager = web_app.WebManager()
                manager.model_readiness = lambda: {"ready": True, "message": "test model"}
                manager.set_session_interaction_mode(str(manager.session["id"]), "Agent")
                manager.send("Создай result.txt")
                thread = manager.turn_thread
                self.assertIsNotNone(thread)
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertFalse(manager.busy)
                events = [event for _, event in manager.hub.events]
                kinds = [event["type"] for event in events]
                self.assertIn("permission_request", kinds)
                self.assertIn("permission_closed", kinds)
                self.assertIn("turn_done", kinds)
                closed = next(event for event in events if event["type"] == "permission_closed")
                self.assertEqual(closed["reason"], "timed_out")
                self.assertIn("не ответил", observed[1])
                workspace = Path(manager.session["cwd"])
                self.assertEqual((workspace / "result.txt").read_text(encoding="utf-8"), "alternative")
                self.assertIn("Готово", manager.session["messages"][-1]["content"])
                shell.assert_not_called()
                manager.close()

    def test_windows_key_polling_times_out_without_reader_thread(self):
        fake = types.SimpleNamespace(kbhit=lambda: False, getwch=lambda: self.fail("no key expected"))
        with mock.patch.dict(sys.modules, {"msvcrt": fake}), \
             mock.patch.object(agent, "_restart_requested", return_value=False):
            started = time.monotonic()
            self.assertIsNone(agent._read_key_win(0.05))
            self.assertLess(time.monotonic() - started, 0.5)
        keys = iter(["\xe0", "H"])
        fake = types.SimpleNamespace(kbhit=lambda: True, getwch=lambda: next(keys))
        with mock.patch.dict(sys.modules, {"msvcrt": fake}):
            self.assertEqual(agent._read_key_win(1), "up")

    @unittest.skipIf(os.name == "nt", "POSIX PTY/pipe test")
    def test_cli_tty_and_pipe_timeout_leave_next_input_available(self):
        import pty
        script = r'''
import agent
agent.PERMISSION_TIMEOUT_SECONDS=0.12
an={"klass":"exec", "parts":[("python x.py","python","exec","script")], "sensitive":[], "danger_reasons":[], "external_write_requires_once":True}
print("RESULT="+agent.ask_permission("python x.py",an,"test"),flush=True)
print("NEXT>",end="",flush=True)
print("NEXT_RESULT="+input(),flush=True)
'''
        for tty in (False, True):
            with self.subTest(tty=tty):
                master = slave = None
                if tty:
                    master, slave = pty.openpty()
                    stdin = slave
                else:
                    stdin = subprocess.PIPE
                proc = subprocess.Popen([sys.executable, "-u", "-c", script], cwd=str(Path(agent.__file__).parent),
                                        stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    output = bytearray()
                    deadline = time.monotonic() + 5
                    while b"NEXT>" not in output and time.monotonic() < deadline:
                        ready, _, _ = select.select([proc.stdout], [], [], 0.5)
                        if ready:
                            chunk = os.read(proc.stdout.fileno(), 4096)
                            if not chunk:
                                break
                            output.extend(chunk)
                    self.assertIn(b"RESULT=timed_out", output)
                    self.assertIn(b"NEXT>", output)
                    if tty:
                        os.write(master, b"next-input\n")
                    else:
                        proc.stdin.write(b"next-input\n")
                        proc.stdin.flush()
                    rest, errors = proc.communicate(timeout=3)
                    output.extend(rest)
                    self.assertEqual(proc.returncode, 0, errors.decode(errors="replace"))
                    self.assertIn(b"NEXT_RESULT=next-input", output)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
                    if master is not None:
                        os.close(master)
                    if slave is not None:
                        os.close(slave)


if __name__ == "__main__":
    unittest.main()
