import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("one_click_launcher_under_test", ROOT / "one_click.py")
one_click = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(one_click)


class OneClickBrowserLauncherTests(unittest.TestCase):
    def test_one_click_bat_starts_orchestrator_not_cli_chat(self):
        text = (ROOT / "3_ONE_CLICK_ALL.bat").read_text(encoding="utf-8")
        self.assertIn("one_click.py", text)
        self.assertNotIn("2_START_AGENT.bat", text)

    def test_orchestrator_launches_web_app_not_terminal_agent(self):
        with (
            mock.patch.object(one_click, "agent_running", return_value=False),
            mock.patch.object(one_click, "legacy_agent_running", return_value=False),
            mock.patch.object(one_click, "reviewer_enabled", return_value=False),
            mock.patch.object(one_click.subprocess, "call", return_value=0) as run,
        ):
            self.assertEqual(one_click.launch_agent(), 0)

        argv = run.call_args.args[0]
        self.assertEqual(Path(argv[1]), ROOT / "web_app.py")
        self.assertNotIn("agent.py", argv[1])

    def test_main_does_not_require_optional_blender_files(self):
        files = ('agent.py', 'runtime_paths.py', 'project_policy.py', 'arena_security.py', 'workspace_ops.py',
                 'workspace_metrics.py', 'web_app.py', 'web_ui.html', 'web/static/app.js',
                 'web/static/app.css', 'launcher_common.py', 'pick_model.py')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in files:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with mock.patch.object(one_click, 'ROOT', root), \
                 mock.patch.object(one_click, 'start_picker', side_effect=RuntimeError('stopped intentionally')) as picker, \
                 mock.patch.object(one_click, 'http_ready', return_value=False), \
                 mock.patch.object(one_click, 'read_pid', return_value=None), \
                 mock.patch.object(one_click, 'process_alive', return_value=False), \
                 mock.patch.object(one_click, 'PICKER_REQUEST', root / 'request'), \
                 mock.patch.object(one_click, 'PICKER_STATUS', root / 'status'):
                self.assertEqual(one_click.main(), 1)
                picker.assert_called_once()

    def test_main_stops_early_if_core_agent_module_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(one_click, "ROOT", Path(tmp)),
                mock.patch.object(one_click, "start_picker") as start_picker,
            ):
                self.assertEqual(one_click.main(), 1)
            start_picker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
