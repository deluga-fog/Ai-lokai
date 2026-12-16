import copy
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

    def _run_chat(self, replies, messages):
        inputs = []
        replies = iter(replies)

        def fake_model(_url, _model, prompt_messages, *args, **kwargs):
            inputs.append(copy.deepcopy(prompt_messages))
            return next(replies)

        with mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "PROMPT_MODE", False), \
             mock.patch.object(agent, "_compact_history", return_value=0), \
             mock.patch.object(agent, "_auto_compact", return_value=""), \
             mock.patch.object(agent, "_note_ctx"), \
             mock.patch.object(agent, "_restart_requested", return_value=False), \
             mock.patch.object(agent, "_reviewer_config", return_value={"enabled": False}), \
             mock.patch.object(agent, "call_model", side_effect=fake_model), \
             mock.patch.object(agent, "run_tool") as run_tool, \
             mock.patch.object(agent, "INJECT", {"buf": bytearray(), "queue": [], "cut": False,
                                                   "was_cut": False, "after_cr": False}), \
             mock.patch.object(agent, "_INTERRUPTED", {"flag": False, "reason": ""}):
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

    def test_repeated_empty_model_responses_end_with_a_clear_nonempty_error(self):
        messages = [
            {"role": "system", "content": "test"},
            {"role": "user", "content": "do the task"},
        ]

        inputs, run_tool = self._run_chat(["", ""], messages)

        self.assertEqual(len(inputs), 2)
        self.assertEqual(messages[-1]["role"], "assistant")
        self.assertIn("дважды вернул пустой ответ", messages[-1]["content"])
        self.assertNotEqual(messages[-1]["content"], "")
        run_tool.assert_not_called()


if __name__ == "__main__":
    unittest.main()
