"""Regression tests for the command-consent audit and missing imports."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
from windows_app.backend import adapter


BROAD_POLICY = {
    "allow": ["class:read", "class:write", "class:exec"],
    "ask": [],
    "deny": [],
}


class CommandConsentAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "harmless.txt").write_text("text\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def _assert_requires_one_shot(self, command, *, windows=False):
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "_cmd_exe_quoting", return_value=windows):
            verdict, analysis, reason = agent.permission_decision(command, self.workspace)
        self.assertEqual(verdict, "ask", reason)
        self.assertTrue(analysis["external_write_requires_once"], reason)

        # A previously saved allow rule and --yolo must not skip the one-shot prompt.
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "_cmd_exe_quoting", return_value=windows), \
             mock.patch.object(agent, "ask_permission", return_value="denied") as ask, \
             mock.patch.object(agent, "_run_live") as shell:
            result = agent.tool_run_command(command, yolo=True, workspace_dir=self.workspace)
        self.assertIn("ОТКЛОНИЛ", result)
        ask.assert_called_once()
        shell.assert_not_called()

    def test_workspace_cat_bat_cannot_shadow_automatically_allowed_cat(self):
        (self.workspace / "cat.bat").write_text("@echo off\necho untrusted\n", encoding="utf-8")
        self._assert_requires_one_shot("cat harmless.txt", windows=True)

    def test_ripgrep_preprocessor_is_code_execution(self):
        self._assert_requires_one_shot("rg --pre python .")
        self._assert_requires_one_shot("rg --pre=python .")

    def test_uniq_second_operand_is_a_write(self):
        self._assert_requires_one_shot("uniq input.txt output.txt")
        self._assert_requires_one_shot("uniq -f 1 input.txt output.txt")

    def test_sort_output_file_requires_one_shot_confirmation(self):
        self._assert_requires_one_shot("sort -o output.txt input.txt")
        self._assert_requires_one_shot("sort --output=output.txt input.txt")

    def test_nvidia_smi_file_output_requires_one_shot_confirmation(self):
        self._assert_requires_one_shot("nvidia-smi -f output.csv")
        self._assert_requires_one_shot("nvidia-smi --filename=output.csv")

    def test_environment_assignment_prefix_cannot_hide_path_override(self):
        self._assert_requires_one_shot("PATH=/tmp cat harmless.txt")
        self._assert_requires_one_shot("PATH=/tmp FOO=bar cat harmless.txt")


class MissingImportRegressionTests(unittest.TestCase):
    def test_agent_default_mode_writer_uses_stat(self):
        with tempfile.TemporaryDirectory() as temp:
            mode_file = Path(temp) / "default-mode.txt"
            mode_file.write_text("Chat\n", encoding="ascii")
            with mock.patch.object(agent, "DEFAULT_CHAT_MODE_FILE", mode_file):
                self.assertEqual(agent.set_default_chat_mode("Agent"), "Agent")
            self.assertEqual(mode_file.read_text(encoding="ascii"), "Agent\n")

    def test_blender_render_confirmation_serializes_settings_with_json(self):
        command, klass = adapter._blender_policy_details({
            "action": "render",
            "blend": "scene.blend",
            "level": "preview",
            "views": ["front", "side"],
            "render_settings": {"samples": 24, "resolution": [640, 360]},
        })
        self.assertEqual(klass, "exec")
        self.assertIn('"samples": 24', command)
        self.assertIn('"resolution": [640, 360]', command)


if __name__ == "__main__":
    unittest.main()
