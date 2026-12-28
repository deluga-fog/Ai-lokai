"""The optional multi-chat workspace remains a separate, offline-only mock."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTOTYPE = ROOT / "prototypes" / "multi_agent_workspace.html"


class MultiAgentWorkspacePrototypeTests(unittest.TestCase):
    def test_standalone_layout_controls_and_independent_chat_modes_are_present(self):
        html = PROTOTYPE.read_text(encoding="utf-8")
        self.assertIn("только прототип", html.lower())
        self.assertIn("чаты открываются вручную", html.lower())
        self.assertIn("это не субагенты", html.lower())
        self.assertEqual(set(re.findall(r'data-count="(\d+)"', html)), {"1", "2", "4", "8"})
        self.assertIn("makeSplitter('vertical'", html)
        self.assertIn("setAttribute('role','separator')", html)
        self.assertIn("На весь экран", html)
        self.assertIn("Вернуть сетку", html)
        self.assertIn("Chat", html)
        self.assertIn("Agent", html)
        self.assertIn("sessionStates", html)
        self.assertIn("scrollTop", html)

    def test_page_has_no_remote_assets_requests_or_persistent_storage(self):
        html = PROTOTYPE.read_text(encoding="utf-8")
        self.assertNotRegex(html, r"https?://")
        self.assertNotRegex(html, r"\b(?:fetch|XMLHttpRequest|WebSocket|localStorage|sessionStorage)\b")
        self.assertNotRegex(html, r"<(?:script|link)[^>]+(?:src|href)=")
        self.assertIn("запросы отключены", html.lower())


if __name__ == "__main__":
    unittest.main()
