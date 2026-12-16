import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
import launcher_common
import one_click
import pick_model


class LauncherCommonTests(unittest.TestCase):
    def test_pid_reader_and_alive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'process.pid'
            self.assertEqual(launcher_common.read_pid(path), 0)
            path.write_text(str(os.getpid()), encoding='ascii')
            self.assertEqual(launcher_common.read_pid(path), os.getpid())
            self.assertTrue(launcher_common.process_alive(os.getpid()))
            self.assertFalse(launcher_common.process_alive(0))
            path.write_text('bad', encoding='ascii')
            self.assertEqual(launcher_common.read_pid(path), 0)

    def test_both_launchers_share_helpers(self):
        self.assertIs(one_click.process_alive, launcher_common.process_alive)
        self.assertIs(pick_model._process_alive, launcher_common.process_alive)
        self.assertIs(one_click.read_pid, launcher_common.read_pid)
        self.assertIs(pick_model._read_pid, launcher_common.read_pid)
        self.assertIs(one_click.legacy_agent_running, launcher_common.legacy_agent_running)
        self.assertIs(pick_model._legacy_agent_running, launcher_common.legacy_agent_running)

    def test_picker_preserves_user_agent_on_shared_probe(self):
        with mock.patch.object(launcher_common, 'http_ready', return_value=True) as ready:
            self.assertTrue(pick_model._http_ready(5001, timeout=0.2))
        ready.assert_called_once_with(5001, 0.2, user_agent='local-agent-picker')


class CollapsedOutputTests(unittest.TestCase):
    def test_collapsed_output_uses_collapsed_rendering(self):
        block = {'body': 'first\nlast'}
        with mock.patch.object(agent, '_block_rows', return_value=[]) as rows:
            agent._print_collapsed(block)
        self.assertFalse(rows.call_args.args[1])


if __name__ == '__main__':
    unittest.main()
