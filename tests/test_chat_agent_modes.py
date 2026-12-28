import base64
import json
import os
import threading
import unittest
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import agent
import web_app


class _LocalProvider(BaseHTTPRequestHandler):
    requests = []
    responses = []
    lock = threading.Lock()

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(size).decode("utf-8"))
        with self.lock:
            self.requests.append(payload)
            reply = self.responses.pop(0) if self.responses else {
                "choices": [{"message": {"role": "assistant", "content": "local response"},
                             "finish_reason": "stop"}]
            }
        if isinstance(reply, tuple):
            content_type, raw_body = reply
            encoded = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        else:
            content_type, encoded = "application/json", json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *_args):
        return


@contextmanager
def _provider():
    _LocalProvider.requests = []
    _LocalProvider.responses = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalProvider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", _LocalProvider
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


class ChatAgentModePayloadTests(unittest.TestCase):
    @staticmethod
    def _bare_manager(session, base_url="http://127.0.0.1:5001/v1"):
        manager = object.__new__(web_app.WebManager)
        manager.lock = threading.RLock()
        manager.hub = None
        manager.session = session
        manager.busy = False
        manager.voice_busy = False
        manager.blender_busy = False
        manager.closed = False
        manager.shutdown_requested = False
        manager.base_url = base_url
        manager.model = "local-test-model"
        manager.yolo = False
        manager.active_request = None
        manager.turn_thread = None
        manager.turn_details = None
        manager.model_readiness = lambda: {"ready": True, "message": "ready"}
        manager._publish = lambda *_args, **_kwargs: None
        return manager

    def _chat_turn(self, base_url, mode, messages, workspace, **session_values):
        session = {"interaction_mode": mode, **session_values}
        with mock.patch.object(agent, "STREAM", False), \
             mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "NATIVE_TOOLS", True), \
             mock.patch.object(agent, "NATIVE_TOOLS_OK", True), \
             mock.patch.dict(agent._INTERRUPTED, {"flag": False, "reason": ""}, clear=False):
            agent.chat_turn(base_url, "local-test-model", messages, False,
                            workspace_dir=workspace, session_context=session)
        return session

    def test_chat_payload_uses_fixed_chat_prompt_and_returned_tool_call_is_blocked(self):
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nsynthetic-image").decode("ascii")
        messages = [
            {"role": "system", "content": "SECRET AGENT INSTRUCTIONS; run_command; embedded Skills"},
            {"role": "user", "content": "Earlier question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "assistant", "content": '<tool>{"name":"run_command","args":{"command":"touch forbidden"}}</tool>'},
            {"role": "tool", "name": "run_command", "content": "orphan trace"},
            {"role": "user", "content": "Результат инструмента run_command:\nsynthetic output"},
            {"role": "user", "content": [
                {"type": "text", "text": "Describe this picture."},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}},
            ]},
        ]
        with TemporaryDirectory() as tmp, _provider() as (url, provider):
            workspace = Path(tmp)
            provider.responses.append({
                "choices": [{
                    "message": {"role": "assistant", "content": None,
                                "tool_calls": [{"id": "synthetic", "type": "function", "function": {
                                    "name": "run_command", "arguments": '{"command":"touch forbidden"}'}}]},
                    "finish_reason": "tool_calls",
                }]
            })
            self._chat_turn(url, "Chat", messages, workspace)
            self.assertEqual(len(provider.requests), 1)
            payload = provider.requests[0]
        self.assertNotIn("tools", payload)
        self.assertNotIn("tool_choice", payload)
        self.assertEqual([item["role"] for item in payload["messages"]],
                         ["system", "user", "assistant", "user"])
        self.assertEqual(payload["messages"][0]["content"], agent.CHAT_SYSTEM_PROMPT)
        self.assertIn("переключить режим с «Чат» на «Агент»", payload["messages"][0]["content"])
        flattened = json.dumps(payload["messages"], ensure_ascii=False)
        for secret in ("SECRET AGENT INSTRUCTIONS", "run_command", "Skills", "orphan trace", "synthetic output"):
            self.assertNotIn(secret, flattened)
        self.assertIn("data:image/png;base64,", flattened)
        self.assertIn("Инструменты и фоновые задачи отключены в режиме Chat", messages[-1]["content"])
        self.assertFalse(hasattr(agent, "tool_run_agent"))
        self.assertNotIn("run_agent", agent.TOOL_REGISTRY)

    def test_streaming_chat_payload_omits_tools_and_blocks_returned_native_tool_call(self):
        tool_delta = {"choices": [{"delta": {"tool_calls": [{
            "index": 0, "id": "synthetic", "type": "function",
            "function": {"name": "run_command", "arguments": json.dumps({"command": "touch forbidden"})},
        }]}, "finish_reason": None}]}
        finished = {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}
        stream = "\n\n".join(("data: " + json.dumps(item) for item in (tool_delta, finished)))
        stream += "\n\ndata: [DONE]\n\n"

        class Progress:
            prompt_tokens = 0
            tokens = 0
            tokens_exact = False

            def add(self, _amount):
                pass

            def observe_usage(self, _amount):
                pass

        with _provider() as (url, provider), \
             mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "NATIVE_TOOLS", True), \
             mock.patch.object(agent, "NATIVE_TOOLS_OK", True), \
             agent.session_tool_scope({"interaction_mode": "Chat"}):
            provider.responses.append(("text/event-stream", stream))
            result, _reasoning = agent._stream_chat(url, "local-test-model", [
                {"role": "system", "content": "must be dropped"},
                {"role": "user", "content": "ordinary conversation"},
            ], 3, Progress())
            self.assertEqual(len(provider.requests), 1)
            payload = provider.requests[0]
        self.assertNotIn("tools", payload)
        self.assertNotIn("tool_choice", payload)
        self.assertEqual([message["role"] for message in payload["messages"]], ["system", "user"])
        self.assertEqual(payload["messages"][0]["content"], agent.CHAT_SYSTEM_PROMPT)
        self.assertNotIn("must be dropped", json.dumps(payload["messages"], ensure_ascii=False))
        self.assertIn("Инструменты и фоновые задачи отключены в режиме Chat", result)

    def test_agent_payload_has_only_active_permitted_tools_and_agent_prompt(self):
        messages = [
            {"role": "system", "content": "Original prompt is refreshed for this workspace."},
            {"role": "user", "content": "Check a local file."},
        ]
        with TemporaryDirectory() as tmp, _provider() as (url, provider):
            self._chat_turn(url, "Agent", messages, Path(tmp), disabled_components=["web"])
            self.assertEqual(len(provider.requests), 1)
            payload = provider.requests[0]
        self.assertIn("tools", payload)
        self.assertEqual(payload.get("tool_choice"), "auto")
        names = {item["function"]["name"] for item in payload["tools"]}
        self.assertIn("run_command", names)
        self.assertNotIn("web_search", names)
        self.assertNotIn("web_fetch", names)
        self.assertNotIn("run_agent", names)
        self.assertTrue(any(message["role"] == "system" and "Доступные инструменты" in message["content"]
                            for message in payload["messages"]))

    def test_chat_direct_dispatch_and_legacy_subagent_request_never_execute(self):
        with mock.patch.object(agent, "_dispatch_run_command", side_effect=AssertionError("must not execute")) as dispatch:
            with agent.session_tool_scope({"interaction_mode": "Chat"}):
                result = agent.run_tool({"name": "run_command", "args": {"command": "touch forbidden"}}, False)
            self.assertIn("отключены в режиме Chat", result)
            dispatch.assert_not_called()
        with mock.patch.object(agent, "call_model", side_effect=AssertionError("must not launch a child model")):
            result = agent.run_tool({"name": "run_agent", "args": {"task": "legacy"}}, False)
        self.assertIn("отменён владельцем миграции Fix4", result)

    def test_agent_turn_owner_cancels_stale_subagent_call_without_child_model_request(self):
        messages = [
            {"role": "system", "content": "Original prompt is refreshed for this workspace."},
            {"role": "user", "content": "Continue this task in the current chat."},
        ]
        with TemporaryDirectory() as tmp, _provider() as (url, provider):
            provider.responses.extend([
                {"choices": [{"message": {"role": "assistant", "content":
                    '<tool>{"name":"run_agent","args":{"task":"legacy child task"}}</tool>'},
                    "finish_reason": "stop"}]},
                {"choices": [{"message": {"role": "assistant", "content": "I will continue in this chat."},
                              "finish_reason": "stop"}]},
            ])
            self._chat_turn(url, "Agent", messages, Path(tmp))
            self.assertEqual(len(provider.requests), 2, "only the parent Agent's two turns may reach the provider")
            names = [{item["function"]["name"] for item in request.get("tools", [])}
                     for request in provider.requests]
        self.assertTrue(all("run_agent" not in offered for offered in names))
        self.assertIn("run_agent", messages[-3]["content"])
        self.assertIn("отменён владельцем миграции Fix4", messages[-2]["content"])
        self.assertEqual(messages[-1]["content"], "I will continue in this chat.")

    def test_chat_attachments_are_bounded_and_only_supported_local_files_are_inlined(self):
        class DeferredThread:
            def __init__(self, target=None, args=(), kwargs=None, **_options):
                self.target, self.args, self.kwargs = target, args, kwargs or {}

            def start(self):
                pass

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = root / "chat-workspace"
            workspace.mkdir()
            session = {"id": "chat-mode-test", "interaction_mode": "Chat", "cwd": str(workspace),
                       "messages": [{"role": "system", "content": "system"}], "ui_details": [],
                       "uploaded_files": []}
            manager = self._bare_manager(session)
            note = workspace / "технические заметки.MD"
            note.write_text("x" * (64 * 1024) + "TAIL-SECRET", encoding="utf-8")
            with mock.patch.object(agent, "_prepare_session_workspace", return_value=workspace), \
                 mock.patch.object(agent, "save_session", return_value=True), \
                 mock.patch.object(agent, "_set_agent_activity"), \
                 mock.patch.object(web_app, "threading", type("ThreadProxy", (), {"Thread": DeferredThread})), \
                 mock.patch.object(manager, "model_readiness", return_value={"ready": True, "message": "ready"}):
                manager.send("Summarize this note.", attachments=[{"name": note.name, "full_path": str(note)}])
            content = manager.session["messages"][-1]["content"]
            prefix = f"Вложение «{note.name}» (текст):\n"
            self.assertIn(prefix, content)
            preview = content.split(prefix, 1)[1]
            self.assertTrue(preview.endswith("\n[файл обрезан до 64 КиБ]"))
            self.assertEqual(len(preview.removesuffix("\n[файл обрезан до 64 КиБ]")), 64 * 1024)
            self.assertNotIn("TAIL-SECRET", content)
            self.assertNotIn(str(note), content)

            image_bytes = b"\x89PNG\r\n\x1a\nfixture-image"
            image = workspace / "схема.png"
            image.write_bytes(image_bytes)
            image_manager = self._bare_manager({**session, "messages": [{"role": "system", "content": "system"}]})
            with mock.patch.object(agent, "_prepare_session_workspace", return_value=workspace), \
                 mock.patch.object(agent, "save_session", return_value=True), \
                 mock.patch.object(agent, "_set_agent_activity"), \
                 mock.patch.object(web_app, "threading", type("ThreadProxy", (), {"Thread": DeferredThread})), \
                 mock.patch.object(image_manager, "model_readiness", return_value={"ready": True, "message": "ready"}):
                image_manager.send("Describe this picture.", images=[{
                    "name": image.name, "full_path": str(image), "type": "image/png",
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }], attachments=[{"name": image.name, "full_path": str(image)}])
            image_content = image_manager.session["messages"][-1]["content"]
            self.assertNotIn("полный путь", json.dumps(image_content, ensure_ascii=False))
            self.assertNotIn("Вложение «схема.png»", json.dumps(image_content, ensure_ascii=False))
            encoded_image = next(part["image_url"]["url"] for part in image_content if part.get("type") == "image_url")
            self.assertEqual(base64.b64decode(encoded_image.split(",", 1)[1]), image_bytes)

    def test_chat_attachments_reject_unsupported_and_over_budget_files(self):
        class DeferredThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

        with TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "chat-workspace"
            workspace.mkdir()
            session = {"id": "chat-mode-limits", "interaction_mode": "Chat", "cwd": str(workspace),
                       "messages": [{"role": "system", "content": "system"}], "ui_details": [],
                       "uploaded_files": []}
            manager = self._bare_manager(session)
            unsupported = workspace / "manual.pdf"
            unsupported.write_text("not offered in Chat mode", encoding="utf-8")
            files = []
            for number in range(5):
                path = workspace / f"note-{number}.txt"
                path.write_text("x" * (64 * 1024), encoding="utf-8")
                files.append({"name": path.name, "full_path": str(path)})
            with mock.patch.object(agent, "_prepare_session_workspace", return_value=workspace), \
                 mock.patch.object(agent, "save_session", return_value=True), \
                 mock.patch.object(agent, "_set_agent_activity"), \
                 mock.patch.object(web_app, "threading", type("ThreadProxy", (), {"Thread": DeferredThread})), \
                 mock.patch.object(manager, "model_readiness", return_value={"ready": True, "message": "ready"}):
                with self.assertRaisesRegex(ValueError, "только изображения и текстовые вложения"):
                    manager.send("Read this.", attachments=[{"name": unsupported.name, "full_path": str(unsupported)}])
                with self.assertRaisesRegex(ValueError, "ограничены 256 КиБ"):
                    manager.send("Read these.", attachments=files)
            self.assertEqual(len(manager.session["messages"]), 1)

    def test_mode_change_during_active_turn_applies_to_next_turn_and_is_persisted(self):
        class DeferredThread:
            def __init__(self, target=None, args=(), kwargs=None, **_options):
                self.target, self.args, self.kwargs = target, args, kwargs or {}

            def start(self):
                pass

            def run(self):
                return self.target(*self.args, **self.kwargs)

        with TemporaryDirectory() as tmp, _provider() as (url, provider):
            root = Path(tmp)
            workspaces = root / "workspaces"
            workspaces.mkdir()
            chats = root / "chats"
            with mock.patch.object(agent, "AGENT_WORKSPACE_DIR", workspaces), \
                 mock.patch.object(agent, "chat_dir", return_value=chats):
                session = agent._new_session(workspaces, interaction_mode="Chat")
                manager = self._bare_manager(session, base_url=url)
                provider.responses.append({
                    "choices": [{"message": {"role": "assistant", "content": "chat response"},
                                 "finish_reason": "stop"}]
                })
                with mock.patch.object(web_app, "threading", type("ThreadProxy", (), {"Thread": DeferredThread})), \
                     mock.patch.object(agent, "WEB_MODE", False), \
                     mock.patch.object(agent, "WEB_EVENT_HOOK", None), \
                     mock.patch.object(agent, "WEB_PERMISSION_HANDLER", None), \
                     mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
                     mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}), \
                     mock.patch.object(agent, "INJECT", {"buf": bytearray(), "queue": [], "cut": False, "was_cut": False, "after_cr": False}), \
                     mock.patch.object(agent, "_restart_requested", return_value=False), \
                     mock.patch.object(agent, "_set_agent_activity"), \
                     mock.patch.object(agent, "_compact_history", return_value=0), \
                     mock.patch.object(agent, "_auto_compact", return_value=""), \
                     mock.patch.object(agent, "STREAM", False), \
                     mock.patch.object(agent, "NATIVE_TOOLS", True), \
                     mock.patch.object(agent, "NATIVE_TOOLS_OK", True), \
                     mock.patch.object(agent, "save_session", wraps=agent.save_session) as save:
                    sent = manager.send("Please answer conversationally.")
                    self.assertTrue(sent["ok"])
                    self.assertTrue(manager.busy)
                    worker = manager.turn_thread
                    self.assertEqual(worker.args[1]["interaction_mode"], "Chat")
                    self.assertEqual(save.call_count, 1)
                    self.assertEqual(manager.set_session_interaction_mode(session["id"], "Agent"), "Agent")
                    self.assertEqual(save.call_count, 1, "mode change must not race the in-flight transcript serializer")
                    worker.run()
                    self.assertEqual(save.call_count, 2)
                    self.assertFalse(manager.busy)
                self.assertEqual(len(provider.requests), 1)
                payload = provider.requests[0]
                persisted = json.loads((chats / f"{session['id']}.json").read_text(encoding="utf-8"))
            self.assertNotIn("tools", payload)
            self.assertEqual([message["role"] for message in payload["messages"]], ["system", "user"])
            self.assertEqual(payload["messages"][0]["content"], agent.CHAT_SYSTEM_PROMPT)
            self.assertEqual(manager.session["interaction_mode"], "Agent")
            self.assertEqual(persisted["interaction_mode"], "Agent")
            self.assertEqual(persisted["ui_details"][-1]["interaction_mode"], "Chat")
            self.assertEqual(manager.session["messages"][-1]["content"], "chat response")

    def test_b1_mode_actions_dispatch_over_csrf_protected_local_route(self):
        class ModeManager:
            base_url = "http://127.0.0.1:5001/v1"

            def __init__(self):
                self.calls = []

            def set_session_interaction_mode(self, session_id, mode):
                self.calls.append(("session", session_id, mode))
                return mode

            def set_default_interaction_mode(self, mode):
                self.calls.append(("default", mode))
                return mode

        manager = ModeManager()
        server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        server.manager, server.csrf_token = manager, "mode-test-csrf"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def post(action, **fields):
            body = json.dumps({"action": action, **fields}).encode("utf-8")
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/b1", data=body,
                headers={"Content-Type": "application/json", "X-CSRF-Token": server.csrf_token,
                         "Origin": f"http://127.0.0.1:{server.server_port}"}, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                return json.loads(response.read().decode("utf-8"))

        try:
            with mock.patch.dict(os.environ, {"AI_DESKTOP_B1": "1"}):
                self.assertEqual(post("set_interaction_mode", session_id="chat-1", mode="Agent")["interaction_mode"], "Agent")
                self.assertEqual(post("set_default_interaction_mode", mode="Chat")["default_interaction_mode"], "Chat")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)
        self.assertEqual(manager.calls, [("session", "chat-1", "Agent"), ("default", "Chat")])

    def test_valid_agent_mode_with_legacy_review_trace_is_owner_cancelled_without_data_loss(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            chats = root / "chats"
            chats.mkdir()
            old_messages = [
                {"role": "user", "content": "historical request"},
                {"role": "assistant", "content": '<tool>{"name":"run_agent","args":{"task":"old"}}</tool>'},
                {"role": "tool", "content": "Результат инструмента run_agent: archived result"},
                {"role": "assistant", "content": "historical answer"},
            ]
            old_details = [{"review": "Historical Reviewer result", "tools": [
                {"name": "run_agent", "status": "owner-cancelled", "result": "archived result"}]}]
            record = {"id": "legacy-agent", "interaction_mode": "Agent", "agent_migration": {"other": "preserve"},
                      "messages": old_messages, "ui_details": old_details}
            (chats / "legacy-agent.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            with (mock.patch.object(agent, "chat_dir", return_value=chats),
                  mock.patch.object(agent, "AGENT_WORKSPACE_DIR", root / "work")):
                migrated = agent.load_session("legacy-agent")
            saved = json.loads((chats / "legacy-agent.json").read_text(encoding="utf-8"))
        self.assertEqual(migrated["interaction_mode"], "Chat")
        self.assertEqual(migrated["agent_migration"], {"other": "preserve", "delegation_reviewer": "owner-cancelled"})
        self.assertEqual(migrated["messages"][1:], old_messages)
        self.assertEqual(migrated["ui_details"], old_details)
        self.assertEqual(saved["messages"][1:], old_messages)
        self.assertEqual(saved["ui_details"], old_details)

    def test_native_legacy_subagent_tool_call_migrates_to_chat_without_data_loss(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            chats = root / "chats"
            chats.mkdir()
            old_messages = [
                {"role": "system", "content": "legacy system"},
                {"role": "user", "content": "legacy request"},
                {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "legacy-native-call", "type": "function",
                    "function": {"name": "run_agent", "arguments": '{"task":"old child"}'},
                }]},
                {"role": "tool", "tool_call_id": "legacy-native-call", "name": "run_agent",
                 "content": "old child result"},
            ]
            record = {"id": "native-legacy", "interaction_mode": "Agent", "messages": old_messages,
                      "ui_details": [{"review": "historical Reviewer result"}]}
            (chats / "native-legacy.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            with (mock.patch.object(agent, "chat_dir", return_value=chats),
                  mock.patch.object(agent, "AGENT_WORKSPACE_DIR", root / "work")):
                migrated = agent.load_session("native-legacy")
            saved = json.loads((chats / "native-legacy.json").read_text(encoding="utf-8"))
        self.assertEqual(migrated["interaction_mode"], "Chat")
        self.assertEqual(migrated["agent_migration"], {"delegation_reviewer": "owner-cancelled"})
        self.assertEqual(migrated["messages"][1:], old_messages[1:])
        self.assertEqual(migrated["ui_details"], record["ui_details"])
        self.assertEqual(saved["messages"][1:], old_messages[1:])
        self.assertEqual(saved["ui_details"], record["ui_details"])

    def test_default_mode_persistence_and_legacy_history_migration(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            chats = root / "chats"
            chats.mkdir()
            default_path = root / "default-mode.txt"
            old_chat = chats / "legacy.json"
            old_chat.write_text(json.dumps({
                "id": "legacy", "created": "2026-01-01", "updated": "2026-01-01",
                "messages": [{"role": "system", "content": "old"}, {"role": "user", "content": "old request"},
                             {"role": "assistant", "content": '<tool>{"name":"run_agent","args":{"task":"old"}}</tool>'}],
            }), encoding="utf-8")
            with mock.patch.object(agent, "DEFAULT_CHAT_MODE_FILE", default_path), \
                 mock.patch.object(agent, "chat_dir", return_value=chats), \
                 mock.patch.object(agent, "AGENT_WORKSPACE_DIR", root / "work"):
                self.assertEqual(agent.default_chat_mode(), "Chat")
                self.assertEqual(agent.set_default_chat_mode("Agent"), "Agent")
                self.assertEqual(agent.default_chat_mode(), "Agent")
                migrated = agent.load_session("legacy")
                self.assertEqual(migrated["interaction_mode"], "Chat")
                self.assertEqual(migrated["agent_migration"], {"delegation_reviewer": "owner-cancelled"})
                saved = json.loads(old_chat.read_text(encoding="utf-8"))
                self.assertEqual(saved["interaction_mode"], "Chat")
                self.assertEqual(saved["agent_migration"]["delegation_reviewer"], "owner-cancelled")
                new_session = agent._new_session(root / "work", interaction_mode=agent.default_chat_mode())
                self.assertEqual(new_session["interaction_mode"], "Agent")


if __name__ == "__main__":
    unittest.main()
