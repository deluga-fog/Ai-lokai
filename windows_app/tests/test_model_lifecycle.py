import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from windows_app.backend.model_lifecycle import LocalModelLifecycle


class FakeProcess:
    def __init__(self, pid=31415):
        self.pid = pid
        self.returncode = None
        self.terminate_called = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminate_called = True
        self.returncode = -15

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


class LocalModelLifecycleStopTests(unittest.TestCase):
    def make_lifecycle(self, root, process=None):
        lifecycle = LocalModelLifecycle(
            Path(root) / 'data', Path(root), platform='nt', port_probe=lambda _port: False)
        lifecycle._owned_process = process
        lifecycle._owned_port = 5001 if process else None
        lifecycle._owned_model = 'synthetic.gguf' if process else ''
        return lifecycle

    def test_stop_terminates_only_the_owned_windows_process_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = FakeProcess()
            lifecycle = self.make_lifecycle(tmp, process)
            with patch('windows_app.backend.model_lifecycle.subprocess.run',
                       return_value=SimpleNamespace(returncode=0)) as run:
                result = lifecycle.stop()

            self.assertEqual(run.call_args.args[0], ['taskkill', '/PID', '31415', '/T', '/F'])
            self.assertEqual(run.call_args.kwargs['creationflags'],
                             getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.assertFalse(process.terminate_called, 'successful tree termination should not fall back to killing only the parent')
            self.assertEqual(result['state'], 'stopped')
            self.assertTrue(result['can_start'])
            self.assertIsNone(lifecycle._owned_process)

    def test_stop_falls_back_to_owned_parent_when_tree_termination_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = FakeProcess()
            lifecycle = self.make_lifecycle(tmp, process)
            with patch('windows_app.backend.model_lifecycle.subprocess.run',
                       return_value=SimpleNamespace(returncode=1)):
                result = lifecycle.stop()

            self.assertTrue(process.terminate_called)
            self.assertEqual(result['state'], 'stopped')
            self.assertIsNone(lifecycle._owned_process)

    def test_stop_reports_a_still_listening_server_as_unmanaged(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = FakeProcess()
            lifecycle = self.make_lifecycle(tmp, process)
            lifecycle._port_probe = lambda _port: True
            lifecycle._readiness_probe = lambda _port: True
            with (patch('windows_app.backend.model_lifecycle.subprocess.run',
                        return_value=SimpleNamespace(returncode=0)),
                  patch('windows_app.backend.model_lifecycle._wait_for_port_release', return_value=False)):
                result = lifecycle.stop()

            self.assertEqual(result['state'], 'running_external')
            self.assertFalse(result['can_start'])
            self.assertFalse(result['can_stop'])
            self.assertIn('порт 5001 всё ещё занят', result['message'])

    def test_stop_does_not_discover_or_kill_an_unowned_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            lifecycle = self.make_lifecycle(tmp)
            with patch('windows_app.backend.model_lifecycle.subprocess.run') as run:
                with self.assertRaisesRegex(RuntimeError, 'не удерживает Popen-процесс'):
                    lifecycle.stop()
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
