import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import agent
import arena_security
import blender_tools


class SecretHandlingTests(unittest.TestCase):
    def test_clean_environment_case_and_wslenv(self):
        env = {'ARENA_API_KEY':'fake-secret', 'arena_api_key':'second-secret',
               'WSLENV':'FOO/u:ARENA_API_KEY/up:BAR:arena_api_key/p', 'FOO':'ok'}
        result = arena_security.scrub_child_env(env)
        self.assertNotIn('ARENA_API_KEY', result)
        self.assertNotIn('arena_api_key', result)
        self.assertEqual(result['WSLENV'], 'FOO/u:BAR')
        self.assertEqual(env['ARENA_API_KEY'], 'fake-secret')

    def test_agent_removes_key_before_any_child(self):
        code = ('import os, agent, subprocess, sys; '
                'print("parent=" + str("ARENA_API_KEY" in os.environ)); '
                'subprocess.run([sys.executable, "-c", "import os; print(\\\"child=\\\"+str(\\\"ARENA_API_KEY\\\" in os.environ))"])')
        env = dict(os.environ, ARENA_API_KEY='fake-secret', WSLENV='ARENA_API_KEY/u:FOO')
        result = subprocess.run([sys.executable, '-c', code], env=env,
                                cwd=Path(agent.__file__).parent, capture_output=True, text=True, check=True)
        self.assertNotIn('fake-secret', result.stdout + result.stderr)
        self.assertIn('parent=False', result.stdout)
        self.assertIn('child=False', result.stdout)

    def test_pipe_key_is_not_in_environment_or_prompt(self):
        code = ('import os, agent; '
                'print("env=" + str("ARENA_API_KEY" in os.environ)); '
                'print("marker=" + str("ARENA_KEY_STDIN" in os.environ)); '
                'print("present=" + str(bool(agent._auth_headers("https://api.arena.ai/v1")))); '
                'print("prompt=" + str("fake-secret" in agent.system_prompt_for_workspace()))')
        env = arena_security.scrub_child_env(os.environ)
        env['ARENA_KEY_STDIN'] = '1'
        result = subprocess.run([sys.executable, '-c', code], input='fake-secret\n', env=env,
                                cwd=Path(agent.__file__).parent, capture_output=True, text=True, check=True)
        self.assertNotIn('fake-secret', result.stdout + result.stderr)
        for item in ('env=False', 'marker=False', 'present=True', 'prompt=False'):
            self.assertIn(item, result.stdout)

    def test_run_live_strips_explicit_env(self):
        with mock.patch.object(agent.subprocess, 'Popen', side_effect=OSError('stop')) as popen:
            with self.assertRaises(OSError):
                agent._run_live('echo ok', {'ARENA_API_KEY':'fake-secret', 'WSLENV':'ARENA_API_KEY/u'})
        self.assertNotIn('ARENA_API_KEY', popen.call_args.kwargs['env'])
        self.assertNotIn('WSLENV', popen.call_args.kwargs['env'])


if __name__ == '__main__': unittest.main()
