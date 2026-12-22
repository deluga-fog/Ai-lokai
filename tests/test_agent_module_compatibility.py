"""The split source sections must remain transparent through the agent facade."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent


class AgentModuleCompatibilityTests(unittest.TestCase):
    def test_moved_functions_share_agent_globals(self):
        for name in (
            "permission_decision", "tool_run_command", "tool_web_fetch", "call_model",
            "chat_turn", "_paint", "run_tool",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(agent, name).__globals__, agent.__dict__)

    def test_patch_via_agent_still_controls_moved_permission_function(self):
        with tempfile.TemporaryDirectory() as temp:
            policy = {"allow": [], "ask": [], "deny": ["class:read"]}
            with mock.patch.object(agent, "_load_policy", return_value=policy):
                verdict, _, _ = agent.permission_decision("cat harmless.txt", Path(temp))
        self.assertEqual(verdict, "deny")


if __name__ == "__main__":
    unittest.main()
