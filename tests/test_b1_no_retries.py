"""A failed POST must not be repeated after an ambiguous curl outcome."""
import subprocess
import unittest
from unittest import mock
import agent


class AmbiguousPostTests(unittest.TestCase):
    def test_timeout_and_failure_do_not_repeat_post_via_urllib(self):
        for outcome in (subprocess.TimeoutExpired('curl', 1),
                        mock.Mock(returncode=7, stderr=b'connection failed')):
            with self.subTest(outcome=outcome), \
                 mock.patch.object(agent.shutil, 'which', return_value='/fake/curl'), \
                 mock.patch.object(agent.subprocess, 'run', side_effect=outcome if isinstance(outcome, Exception) else None,
                                   return_value=outcome if not isinstance(outcome, Exception) else None) as run, \
                 mock.patch.object(agent.urllib.request, 'urlopen') as fallback:
                message, status = agent.fetch('https://example.invalid/', data={'q':'synthetic'})
                self.assertEqual(status, 0)
                self.assertIn('повтор отключён', message)
                run.assert_called_once()
                fallback.assert_not_called()
