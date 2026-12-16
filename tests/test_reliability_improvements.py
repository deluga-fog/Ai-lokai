import io
import os
import signal
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent
import pick_model
import web_app


class CommandTreeTests(unittest.TestCase):
    def test_posix_kills_process_group(self):
        proc = mock.Mock(pid=12345)
        with mock.patch.object(agent.os, 'name', 'posix'), mock.patch.object(agent.os, 'killpg') as killpg:
            agent._kill_command_tree(proc)
        killpg.assert_called_once_with(12345, signal.SIGKILL)
        proc.kill.assert_not_called()

    def test_windows_taskkill_failure_falls_back(self):
        proc = mock.Mock(pid=12345)
        with mock.patch.object(agent.os, 'name', 'nt'), mock.patch.object(agent.subprocess, 'run', return_value=mock.Mock(returncode=1)) as run:
            agent._kill_command_tree(proc)
        run.assert_called_once_with(['taskkill', '/PID', '12345', '/T', '/F'], capture_output=True, text=True, timeout=10)
        proc.kill.assert_called_once_with()

    def test_timeout_kills_tree_and_reports_timeout(self):
        proc = mock.Mock(pid=12345, stdout=io.StringIO(''), stderr=io.StringIO(''))
        proc.wait.side_effect = [subprocess.TimeoutExpired('cmd', .3), 0]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(agent.subprocess, 'Popen', return_value=proc) as popen, \
             mock.patch.object(agent, '_kill_command_tree') as kill, \
             mock.patch.object(agent.time, 'perf_counter', side_effect=[0, 301]), \
             mock.patch.object(agent, '_KeyWatch') as watch, \
             mock.patch.object(agent, 'WEB_MODE', False), \
             mock.patch.object(agent.PANEL, 'close_panel'), \
             mock.patch.object(agent.LIVE_AREA, 'clear'):
            watch.return_value.start.return_value = mock.Mock()
            with self.assertRaises(subprocess.TimeoutExpired):
                agent._run_live('cmd', os.environ.copy(), tmp)
        kill.assert_called_once_with(proc)
        self.assertEqual(popen.call_args.kwargs['start_new_session'], os.name != 'nt')


class ContextFileTests(unittest.TestCase):
    def test_save_context_exact_crlf_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pick_model, 'ROOT', Path(tmp)):
            pick_model.save_context(16384)
            self.assertEqual((Path(tmp) / 'agent_context.bat').read_bytes(), b'@set "AI_CONTEXT=16384"\r\n')
            self.assertEqual(pick_model.load_last_context(), 16384)


class WorkspaceCacheTests(unittest.TestCase):
    def setUp(self):
        self.manager = object.__new__(web_app.WebManager)
        self.manager.lock = threading.RLock()

    def test_cache_expiration_paths_and_explicit_refresh(self):
        with mock.patch.object(web_app.agent_core, 'workspace_size_bytes', side_effect=[10, 20, 30, 40]) as scan, \
             mock.patch.object(web_app.time, 'monotonic', side_effect=[0, 0, 5, 11, 11, 12, 12, 13, 13]):
            self.assertEqual(self.manager._workspace_size_cached('one'), 10)
            self.assertEqual(self.manager._workspace_size_cached('one'), 10)
            self.assertEqual(self.manager._workspace_size_cached('one'), 20)
            self.assertEqual(self.manager._workspace_size_cached('two'), 30)
            self.assertEqual(self.manager._workspace_size_cached('two', refresh=True), 40)
        self.assertEqual(scan.call_count, 4)


if __name__ == '__main__':
    unittest.main()
