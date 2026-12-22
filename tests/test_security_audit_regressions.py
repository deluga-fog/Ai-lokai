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
        self.assertTrue(
            analysis.get("external_write_requires_once") or analysis.get("external_read_requires_once"),
            reason,
        )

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
        for command, windows in (
            ("sort -o output.txt input.txt", False),
            ("sort --output=output.txt input.txt", False),
            ("sort -ro output.txt input.txt", False),
            ("sort --out=output.txt input.txt", False),
            ("sort /r input.txt", True),
            ("sort /o output.txt input.txt", True),
            ("sort /o:output.txt input.txt", True),
        ):
            with self.subTest(command=command):
                self._assert_requires_one_shot(command, windows=windows)

    def test_tree_and_less_output_file_options_require_one_shot_confirmation(self):
        self._assert_requires_one_shot("tree -o tree.txt")
        self._assert_requires_one_shot("less -o less.log harmless.txt")

    def test_unlisted_read_command_flags_require_confirmation(self):
        self._assert_requires_one_shot("sort --unknown-option harmless.txt")
        self._assert_requires_one_shot("tree --unknown-option")
        self._assert_requires_one_shot("less --unknown-option harmless.txt")

    def test_only_explicitly_safe_sort_tree_and_less_flags_auto_allow(self):
        commands = [
            "sort -r harmless.txt",
            "sort -f -r harmless.txt",
            "tree -L 2",
            "tree -d",
            "less -N harmless.txt",
            "less -S harmless.txt",
        ]
        with mock.patch.object(agent, "_load_policy", return_value={"allow": [], "ask": [], "deny": []}):
            for command in commands:
                with self.subTest(command=command):
                    verdict, _analysis, reason = agent.permission_decision(command, self.workspace)
                    self.assertEqual(verdict, "allow", reason)

    def test_subdirectory_cat_bat_cannot_shadow_cat_after_cd(self):
        sub = self.workspace / "sub"
        sub.mkdir()
        (sub / "cat.bat").write_text("@echo off\necho untrusted\n", encoding="utf-8")
        self._assert_requires_one_shot("cd sub && cat x", windows=True)

    def test_cd_subdirectory_read_stays_auto_allowed_without_local_shadow(self):
        sub = self.workspace / "sub"
        sub.mkdir()
        (sub / "x").write_text("safe\n", encoding="utf-8")
        with mock.patch.object(agent, "_load_policy", return_value={"allow": [], "ask": [], "deny": []}), \
             mock.patch.object(agent, "_cmd_exe_quoting", return_value=True):
            verdict, _analysis, reason = agent.permission_decision("cd sub && cat x", self.workspace)
        self.assertEqual(verdict, "allow", reason)

    def test_external_reads_through_search_and_shell_redirection_require_confirmation(self):
        outside = self.workspace.parent / f"{self.workspace.name}-outside"
        outside.mkdir()
        outside_file = outside / "secret.txt"
        outside_file.write_text("secret\n", encoding="utf-8")
        self._assert_requires_one_shot(f'cat "{outside_file}"')
        self._assert_requires_one_shot(f'cat < "{outside_file}"')
        self._assert_requires_one_shot(f'cat <> "{outside_file}"')
        self._assert_requires_one_shot("cat <&3")
        self._assert_requires_one_shot(f'rg --files "{outside}"')

    def test_file_list_and_ignore_file_options_cannot_hide_external_reads(self):
        outside = self.workspace.parent / f"{self.workspace.name}-option-input.txt"
        outside.write_text("*.secret\\n", encoding="utf-8")
        commands = [
            f'grep --exclude-from "{outside}" secret harmless.txt',
            f'rg --ignore-file "{outside}" secret harmless.txt',
            f'rg --config-path "{outside}" secret harmless.txt',
            f'du --files0-from "{outside}"',
            f'find -files0-from "{outside}" -name secret.txt',
        ]
        for command in commands:
            with self.subTest(command=command):
                self._assert_requires_one_shot(command)

    def test_recursive_symlink_following_commands_require_confirmation(self):
        for command in ("find -L . -name secret.txt", "rg --follow secret .",
                        "grep -R secret .", "ls -L", "du -L"):
            with self.subTest(command=command):
                self._assert_requires_one_shot(command)

    def test_glob_and_brace_expansion_cannot_hide_external_file_reads(self):
        outside = self.workspace.parent / f"{self.workspace.name}-outside.txt"
        outside.write_text("outside\n", encoding="utf-8")
        link = self.workspace / "outside.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        self._assert_requires_one_shot("cat *.txt")
        self._assert_requires_one_shot("cat {harmless.txt,../outside.txt}")

    def test_external_read_prompt_cannot_create_a_persistent_allow_rule(self):
        outside = self.workspace.parent / f"{self.workspace.name}-private.txt"
        command = f'cat "{outside}"'
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY):
            verdict, analysis, reason = agent.permission_decision(command, self.workspace)
        self.assertEqual(verdict, "ask", reason)
        with mock.patch.object(agent, "WEB_MODE", False), \
             mock.patch.object(agent, "_menu_choice", return_value="a"), \
             mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "_save_policy") as save:
            answer = agent.ask_permission(command, analysis, reason)
        self.assertEqual(answer, "denied")
        save.assert_not_called()

    def test_environment_command_without_arguments_requires_confirmation(self):
        self._assert_requires_one_shot("env")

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
