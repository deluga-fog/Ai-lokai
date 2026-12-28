"""Basic offline checks for the standalone design prototype."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'prototype'


class PrototypeTests(unittest.TestCase):
    def test_assets_and_view_only_notice(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        self.assertIn('прототип', html.lower())
        self.assertIn('не подключён к ядру', html)
        self.assertTrue((ROOT / 'style.css').is_file())
        self.assertTrue((ROOT / 'app.js').is_file())
        self.assertIn('disabled', html)

    def test_all_navigation_pages_have_definitions(self):
        html = (ROOT / 'index.html').read_text(encoding='utf-8')
        js = (ROOT / 'app.js').read_text(encoding='utf-8')
        for page in set(re.findall(r'data-page="([a-z]+)"', html)) - {'chat'}:
            with self.subTest(page=page):
                self.assertRegex(js, rf'\b{page}:\s*\{{')

    def test_static_no_agent_or_remote_dependencies(self):
        text = '\n'.join((ROOT / name).read_text(encoding='utf-8') for name in ('index.html', 'app.js', 'style.css'))
        self.assertNotRegex(text, r'https?://(?!www\.w3\.org/2000/svg)')
        self.assertNotRegex(text, r'\b(fetch|XMLHttpRequest|WebSocket|localStorage|sessionStorage)\s*[.(]')


if __name__ == '__main__':
    unittest.main()
