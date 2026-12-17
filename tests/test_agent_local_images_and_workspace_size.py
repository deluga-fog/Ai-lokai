import base64
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent
import web_app


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"test-image-content"


class WorkspaceSizeTests(unittest.TestCase):
    def test_size_counts_nested_regular_files_without_following_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "chat"
            root.mkdir()
            (root / "one.bin").write_bytes(b"abc")
            nested = root / "nested"
            nested.mkdir()
            (nested / "two.bin").write_bytes(b"12345")
            external = Path(tmp) / "outside"
            external.mkdir()
            (external / "large.bin").write_bytes(b"x" * 100)
            try:
                (root / "linked-outside").symlink_to(external, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            self.assertEqual(agent.workspace_size_bytes(root), 8)

    def test_size_markers_have_two_informational_thresholds(self):
        limit = agent.WORKSPACE_LIMIT_BYTES
        warning = agent.WORKSPACE_WARNING_BYTES
        self.assertEqual(warning, limit * 5 // 4)
        self.assertEqual(agent.workspace_size_level(limit), "")
        self.assertEqual(agent.workspace_size_level(limit + 1), "mild")
        self.assertEqual(agent.workspace_size_level(warning), "mild")
        self.assertEqual(agent.workspace_size_level(warning + 1), "high")

    def test_web_state_reports_active_chat_folder_size_and_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "chat-one"
            workspace.mkdir()
            manager = object.__new__(web_app.WebManager)
            manager.lock = threading.RLock()
            manager.session = {
                "id": "chat-one",
                "cwd": str(workspace),
                "messages": [
                    {"role": "system", "content": "system"},
                    {"role": "user", "content": "hello"},
                ],
                "ui_details": [],
            }
            manager.busy = False
            manager.model = "test-model"
            size = agent.WORKSPACE_LIMIT_BYTES + 10
            with mock.patch.object(agent, "list_sessions", return_value=[]), \
                 mock.patch.object(agent, "workspace_size_bytes", return_value=size), \
                 mock.patch.object(agent, "is_vision_enabled", return_value=True), \
                 mock.patch.object(agent, "_reviewer_config", return_value={"enabled": False}), \
                 mock.patch.object(web_app, "ROOT", Path(tmp)):
                state = manager.state_payload()
        self.assertEqual(state["workspace_dir"], str(workspace))
        self.assertEqual(state["workspace_size_bytes"], size)
        self.assertEqual(state["workspace_limit_bytes"], agent.WORKSPACE_LIMIT_BYTES)
        self.assertEqual(state["workspace_warning_bytes"], agent.WORKSPACE_WARNING_BYTES)
        self.assertEqual(state["workspace_size_level"], "mild")
        self.assertTrue(state["vision_enabled"])


class LocalImageToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / "workspace" / "chat-one"
        self.workspace.mkdir(parents=True)
        self.local_image = self.workspace / "local.png"
        self.local_image.write_bytes(PNG_BYTES)
        self.external_image = self.root / "outside.png"
        self.external_image.write_bytes(PNG_BYTES)
        self.empty_policy = {"allow": [], "ask": [], "deny": []}

    def tearDown(self):
        self.temp.cleanup()

    def _read(self, path, *, yolo=False):
        return agent.tool_read_image(str(path), "Describe it", yolo=yolo,
                                     workspace_dir=self.workspace)

    def test_vision_is_enabled_only_when_setting_model_and_matching_mmproj_exist(self):
        models = self.root / "models"
        models.mkdir()
        model = models / "demo-Q4_K_M.gguf"
        model.write_bytes(b"model")
        (models / "mmproj-demo-F16.gguf").write_bytes(b"projector")
        state = self.root / "primary_server.conf"
        state.write_text(f"model={model}\n", encoding="utf-8")
        setting = self.root / "vision_mode.txt"
        setting.write_text("1", encoding="ascii")
        with mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "MODELS_DIR", models), \
             mock.patch.object(agent, "PRIMARY_SERVER_STATE_FILE", state), \
             mock.patch.object(agent, "VISION_MODE_FILE", setting):
            self.assertTrue(agent.is_vision_enabled())
            setting.write_text("0", encoding="ascii")
            self.assertFalse(agent.is_vision_enabled())
            setting.write_text("1", encoding="ascii")
            (models / "mmproj-demo-F16.gguf").unlink()
            self.assertFalse(agent.is_vision_enabled())

    def test_relative_image_inside_chat_workspace_is_sent_without_confirmation(self):
        original = self.local_image.read_bytes()
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "ask_permission") as ask:
            result = agent.tool_read_image("local.png", "What is shown?", yolo=True,
                                           workspace_dir=self.workspace)
        ask.assert_not_called()
        self.assertIsInstance(result, agent.ReadImageToolResult)
        self.assertIsNotNone(result.message)
        parts = result.message["content"]
        self.assertTrue(parts[0]["text"].startswith(agent.LOCAL_IMAGE_CONTEXT_PREFIX))
        url = parts[1]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), PNG_BYTES)
        self.assertEqual(self.local_image.read_bytes(), original)
        self.assertIn("не изменялся", result.display)

    def test_external_image_requires_one_shot_confirmation_even_in_yolo_mode(self):
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "ask_permission", return_value="allowed") as ask:
            result = self._read(self.external_image, yolo=True)
        ask.assert_called_once()
        command, analysis, reason = ask.call_args.args
        self.assertIn("read_image", command)
        self.assertTrue(analysis["external_write_requires_once"])
        self.assertEqual(analysis["external_write_targets"], [str(self.external_image.resolve())])
        self.assertIn("разовое", reason)
        self.assertIsNotNone(result.message)

    def test_external_image_denial_and_timeout_do_not_pass_image(self):
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "ask_permission", return_value="denied") as ask:
            denied = self._read(self.external_image)
        ask.assert_called_once()
        self.assertIsNone(denied.message)
        self.assertIn("отклонил", denied.display)

        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "ask_permission", return_value="timeout"):
            timed_out = self._read(self.external_image)
        self.assertIsNone(timed_out.message)
        self.assertIn("30 минут", timed_out.display)
        self.assertIn("попробуй другой безопасный путь", timed_out.display)

    def test_saved_deny_rule_blocks_external_image_without_prompt(self):
        target = self.external_image.resolve()
        denied_rule = agent._read_image_command(target)
        policy = {"allow": [], "ask": [], "deny": [denied_rule]}
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=policy), \
             mock.patch.object(agent, "ask_permission") as ask:
            result = self._read(target)
        ask.assert_not_called()
        self.assertIsNone(result.message)
        self.assertIn("ЗАПРЕЩЕНО", result.display)

    def test_symlink_inside_chat_that_resolves_outside_still_requires_confirmation(self):
        link = self.workspace / "outside-link.png"
        try:
            link.symlink_to(self.external_image)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "ask_permission", return_value="allowed") as ask:
            result = self._read(link)
        ask.assert_called_once()
        self.assertIsNotNone(result.message)

    def test_disabled_vision_does_not_read_or_request_permission(self):
        with mock.patch.object(agent, "is_vision_enabled", return_value=False), \
             mock.patch.object(agent, "ask_permission") as ask, \
             mock.patch.object(Path, "open", side_effect=AssertionError("must not read file")):
            result = self._read(self.local_image)
        ask.assert_not_called()
        self.assertIsNone(result.message)
        self.assertIn("Зрение выключено", result.display)

    def test_unsupported_file_is_not_passed_to_vision(self):
        text_file = self.workspace / "not-an-image.png"
        text_file.write_text("not a png", encoding="utf-8")
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy):
            result = self._read(text_file)
        self.assertIsNone(result.message)
        self.assertIn("не распознан", result.display)

    def test_tool_event_and_model_history_never_expose_base64_in_tool_result(self):
        events = []
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "_ui_event", side_effect=lambda *a, **kw: events.append((a, kw))), \
             mock.patch.object(agent, "_tool_role_enabled", return_value=False):
            result = agent.run_tool({"name": "read_image", "args": {"path": "local.png"}},
                                    yolo=False, workspace_dir=self.workspace)
            messages = agent._tool_result_messages("read_image", result)
        self.assertIsInstance(result, agent.ReadImageToolResult)
        tool_end = next(kwargs for args, kwargs in events if args and args[0] == "tool_end")
        self.assertNotIn(base64.b64encode(PNG_BYTES).decode("ascii"), tool_end["result"])
        self.assertEqual(len(messages), 2)
        self.assertTrue(messages[0]["content"].startswith("Результат инструмента read_image:"))
        self.assertEqual(agent._real_user_text(messages[1]), None)
        self.assertIn(base64.b64encode(PNG_BYTES).decode("ascii"), messages[1]["content"][1]["image_url"]["url"])

    def test_chat_turn_includes_local_image_in_the_next_model_request(self):
        request = f"Describe this image: {self.local_image}"
        messages = [
            {"role": "system", "content": "test system"},
            {"role": "user", "content": request},
        ]
        replies = iter([
            '<tool>{"name":"read_image","args":{"path":"local.png","question":"Describe it"}}</tool>',
            "It shows a small test image.",
        ])
        model_inputs = []

        def fake_model(_base_url, _model, prompt_messages, **_kwargs):
            model_inputs.append(copy.deepcopy(prompt_messages))
            return next(replies)

        with mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "_tool_role_enabled", return_value=False), \
             mock.patch.object(agent, "_compact_history", return_value=0), \
             mock.patch.object(agent, "_auto_compact", return_value=""), \
             mock.patch.object(agent, "_note_ctx"), \
             mock.patch.object(agent, "_restart_requested", return_value=False), \
             mock.patch.object(agent, "_reviewer_config", return_value={"enabled": False}), \
             mock.patch.object(agent, "call_model", side_effect=fake_model):
            agent.chat_turn("http://127.0.0.1:5001/v1", "test-model", messages,
                            yolo=False, workspace_dir=self.workspace)

        self.assertEqual(len(model_inputs), 2)
        payloads = [message for message in model_inputs[1]
                    if isinstance(message.get("content"), list)
                    and any(part.get("type") == "image_url" for part in message["content"])]
        self.assertEqual(len(payloads), 1)
        url = payloads[0]["content"][1]["image_url"]["url"]
        self.assertEqual(base64.b64decode(url.split(",", 1)[1]), PNG_BYTES)
        self.assertEqual(messages[-1]["content"], "It shows a small test image.")

    def test_local_image_payload_is_replaced_before_session_is_saved(self):
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy):
            result = self._read(self.local_image)
        session = {
            "id": "local-image-test",
            "created": "2026-12-05T00:00:00",
            "cwd": str(self.workspace),
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "Describe local.png"},
                *agent._tool_result_messages("read_image", result),
            ],
            "ui_details": [],
        }
        chat_dir = self.root / "saved-chats"
        with mock.patch.object(agent, "is_vision_enabled", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=self.empty_policy), \
             mock.patch.object(agent, "chat_dir", return_value=chat_dir):
            self.assertTrue(agent.save_session(session))
        saved = (chat_dir / "local-image-test.json").read_text(encoding="utf-8")
        self.assertIn(agent._IMAGE_PLACEHOLDER, saved)
        self.assertNotIn(base64.b64encode(PNG_BYTES).decode("ascii"), saved)
        self.assertIn(base64.b64encode(PNG_BYTES).decode("ascii"),
                      session["messages"][-1]["content"][1]["image_url"]["url"])

    def test_web_attachment_upload_and_display_still_work_without_exposing_bytes(self):
        manager = object.__new__(web_app.WebManager)
        manager.lock = threading.RLock()
        manager.session = {
            "id": "web-image-test",
            "messages": [{"role": "system", "content": "system"}],
            "ui_details": [],
        }
        manager.busy = False
        manager.translation_busy = False
        manager.closed = False
        manager.shutdown_requested = False
        manager.model_readiness = lambda: {"ready": True, "message": "ready"}
        encoded = base64.b64encode(PNG_BYTES).decode("ascii")

        class DummyThread:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs

            def start(self):
                pass

        with mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "save_session", return_value=True), \
             mock.patch.object(agent, "_set_agent_activity"), \
             mock.patch.object(manager, "_publish"), \
             mock.patch.object(web_app.threading, "Thread", DummyThread):
            result = manager.send("What is shown?", {"type": "image/png", "data": encoded})
        self.assertEqual(result["session_id"], "web-image-test")
        visible = web_app._history_for_ui(manager.session)
        self.assertEqual(len(visible), 1)
        self.assertTrue(visible[0]["has_image"])
        self.assertEqual(visible[0]["content"], "What is shown?")
        self.assertNotIn(encoded, visible[0]["content"])
        saved_content = manager.session["messages"][-1]["content"]
        self.assertEqual(base64.b64decode(saved_content[1]["image_url"]["url"].split(",", 1)[1]), PNG_BYTES)

    def test_cli_image_command_still_dispatches_a_multimodal_message(self):
        image = self.workspace / "cli-photo.png"
        image.write_bytes(PNG_BYTES)
        session = {"id": "cli-image-test", "messages": [{"role": "system", "content": "system"}]}
        observed = []

        def fake_turn(_base_url, _model, messages, _yolo, **_kwargs):
            observed.append(copy.deepcopy(messages))

        with mock.patch("sys.argv", ["agent.py", "--new"]), \
             mock.patch.object(agent, "ensure_agent_workspace"), \
             mock.patch.object(agent, "ensure_skill_files"), \
             mock.patch.object(agent, "_claim_agent_instance", return_value=True), \
             mock.patch.object(agent, "_restart_requested", return_value=False), \
             mock.patch.object(agent, "_status_line", return_value="status"), \
             mock.patch.object(agent, "_reviewer_config", return_value={"enabled": False}), \
             mock.patch.object(agent, "list_sessions", return_value=[]), \
             mock.patch.object(agent, "_new_session", return_value=session), \
             mock.patch.object(agent, "_prepare_session_workspace", return_value=self.workspace), \
             mock.patch.object(agent, "_set_agent_activity"), \
             mock.patch.object(agent, "read_prompt", side_effect=[f"/image {image} Describe it", "/exit"]), \
             mock.patch.object(agent, "chat_turn", side_effect=fake_turn), \
             mock.patch.object(agent, "save_session", return_value=True), \
             mock.patch.object(agent, "_idle_compact_start"), \
             mock.patch.object(agent, "_idle_join"):
            agent.main()

        self.assertEqual(len(observed), 1)
        content = observed[0][-1]["content"]
        self.assertEqual(content[0]["text"], "Describe it")
        self.assertEqual(base64.b64decode(content[1]["image_url"]["url"].split(",", 1)[1]), PNG_BYTES)

    def test_read_image_tool_parsing_supports_text_native_and_function_forms(self):
        samples = [

            '<tool>{"name":"read_image","args":{"path":"a.png","question":"what"}}</tool>',
            'read_image {"path":"a.png","question":"what"}',
            'read_image("a.png", "what")',
            'read_image(path="a.png", question="what")',
            '<tool_call><function=read_image><parameter=path>a.png</parameter>'
            '<parameter=question>what</parameter></function></tool_call>',
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(agent.parse_tool_call(sample), {
                    "name": "read_image", "args": {"path": "a.png", "question": "what"}
                })

    def test_image_requests_are_routed_as_local_tasks(self):
        request = "Describe what is shown in /tmp/sample.png"
        self.assertTrue(agent._is_local_image_request(request))
        self.assertTrue(agent._is_local_task(request))
        with mock.patch.object(agent, 'is_vision_enabled', return_value=True):
            self.assertIn("read_image", agent._local_nudge("web_search", image_task=True))
        with mock.patch.object(agent, 'is_vision_enabled', return_value=False):
            self.assertNotIn("read_image", agent._local_nudge("web_search", image_task=True))


if __name__ == "__main__":
    unittest.main()
