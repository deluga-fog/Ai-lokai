import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent


class SmartCacheToolCallGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name) / "chat"
        self.workspace.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _run_chat(self, replies, messages, *, tool_result=None):
        inputs = []
        replies = iter(replies)

        def fake_model(_url, _model, prompt_messages, *args, **kwargs):
            inputs.append(copy.deepcopy(prompt_messages))
            return next(replies)

        with mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "_compact_history", return_value=0), \
             mock.patch.object(agent, "_auto_compact", return_value=""), \
             mock.patch.object(agent, "_note_ctx"), \
             mock.patch.object(agent, "_restart_requested", return_value=False), \
             mock.patch.object(agent, "call_model", side_effect=fake_model), \
             mock.patch.object(agent, "run_tool") as run_tool, \
             mock.patch.object(agent, "INJECT", {"buf": bytearray(), "queue": [], "cut": False,
                                                   "was_cut": False, "after_cr": False}), \
             mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}):
            if tool_result is not None:
                run_tool.return_value = tool_result
            agent.chat_turn("http://127.0.0.1:5001/v1", "test-model", messages,
                            yolo=False, workspace_dir=self.workspace)
        return inputs, run_tool

    def test_unclosed_text_tool_call_is_rejected_and_not_reused_in_retry_prompt(self):
        partial = '<tool>{"name":"run_command","args":{"command":"echo unsafe"}}'
        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "run a command"},
        ]

        inputs, run_tool = self._run_chat([partial, "Готово."], messages)

        self.assertEqual(len(inputs), 2)
        retry_text = "\n".join(str(item.get("content", "")) for item in inputs[1])
        self.assertNotIn(partial, retry_text)
        self.assertIn("вызов инструмента отброшен", retry_text)
        self.assertIn("закрой все теги", retry_text)
        run_tool.assert_not_called()
        self.assertEqual(messages[-1]["content"], "Готово.")

    def test_stray_and_unclosed_tool_markup_are_rejected(self):
        samples = [
            '<tool>{"name":"web_search","args":{"query":"x"}}',
            "</tool>",
            "<tool_call><function=run_command><parameter=command>echo hi</parameter></function>",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                with self.assertRaises(ValueError):
                    agent.parse_tool_call(sample)

    def test_tool_tag_mentioned_in_prose_is_not_misclassified(self):
        self.assertIsNone(agent.parse_tool_call("Тег </tool> иногда виден в логах KoboldCpp."))

    def test_empty_model_response_does_not_retry_and_saves_error(self):
        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "do the task"},
        ]

        inputs, run_tool = self._run_chat(["", ""], messages)

        self.assertEqual(len(inputs), 1)
        self.assertEqual(messages[-1]["role"], "assistant")
        self.assertIn("автоматический повтор отключён", messages[-1]["content"])
        self.assertNotEqual(messages[-1]["content"], "")
        run_tool.assert_not_called()

    def test_repeated_blender_call_stops_instead_of_reasking_forever(self):
        call = '<tool>{"name":"blender","args":{"action":"python","code":"print(1)"}}</tool>'
        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "create a Blender scene"},
        ]

        inputs, run_tool = self._run_chat(
            [call, call, call, "This reply must never be requested."], messages,
            tool_result="Ошибка Blender: synthetic failure",
        )

        self.assertEqual(len(inputs), 3)
        run_tool.assert_called_once()
        self.assertEqual(messages[-1]["role"], "assistant")
        self.assertIn("модель повторно запросила", messages[-1]["content"].lower())
        self.assertNotIn("<tool>", messages[-1]["content"])
        self.assertIn("уже выполнялся", "\n".join(
            str(item.get("content", "")) for item in inputs[-1]
        ))

    def test_consecutive_tool_errors_stop_the_turn_with_a_saved_explanation(self):
        def blender_call(index):
            payload = {"name": "blender", "args": {"action": "python", "code": f"print({index})"}}
            return "<tool>" + json.dumps(payload) + "</tool>"

        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "create a Blender scene"},
        ]
        replies = [blender_call(index) for index in range(agent.MAX_CONSECUTIVE_TOOL_ERRORS)]
        replies.append("This reply must never be requested.")

        inputs, run_tool = self._run_chat(
            replies, messages, tool_result="Ошибка Blender: synthetic failure",
        )

        self.assertEqual(len(inputs), agent.MAX_CONSECUTIVE_TOOL_ERRORS)
        self.assertEqual(run_tool.call_count, agent.MAX_CONSECUTIVE_TOOL_ERRORS)
        self.assertEqual(messages[-1]["role"], "assistant")
        self.assertIn("последовательных ошибок инструментов", messages[-1]["content"].lower())

    def test_distinct_tool_calls_are_bounded_per_turn(self):
        def blender_call(index):
            payload = {"name": "blender", "args": {"action": "python", "code": f"print({index})"}}
            return "<tool>" + json.dumps(payload) + "</tool>"

        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "create a Blender scene"},
        ]
        replies = [blender_call(index) for index in range(agent.MAX_TOOL_CALLS_PER_TURN + 1)]

        inputs, run_tool = self._run_chat(replies, messages, tool_result="Операция выполнена.")

        self.assertEqual(len(inputs), agent.MAX_TOOL_CALLS_PER_TURN + 1)
        self.assertEqual(run_tool.call_count, agent.MAX_TOOL_CALLS_PER_TURN)
        self.assertEqual(messages[-1]["role"], "assistant")
        self.assertIn(f"лимит {agent.MAX_TOOL_CALLS_PER_TURN} вызовов", messages[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
