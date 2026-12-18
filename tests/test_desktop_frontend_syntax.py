"""Parse every Desktop frontend JavaScript module as an ES module when Node is available."""
from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "windows_app" / "frontend"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node.js is unavailable; Desktop module syntax check skipped")
class DesktopFrontendSyntaxTests(unittest.TestCase):
    def test_activity_contract_status_grouping_and_redaction(self):
        result = subprocess.run(
            [NODE, str(ROOT / "windows_app/tests/activity_contract.mjs")],
            text=True, capture_output=True, cwd=ROOT, timeout=15, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_all_desktop_frontend_javascript_parses_as_esm(self):
        modules = sorted(path for path in FRONTEND.rglob("*")
                         if path.is_file() and path.suffix in {".js", ".mjs"})
        self.assertTrue(modules, f"No JavaScript modules found beneath {FRONTEND}")

        failures = []
        for path in modules:
            result = subprocess.run(
                [NODE, "--input-type=module", "--check"],
                input=path.read_text(encoding="utf-8"),
                text=True,
                capture_output=True,
                cwd=ROOT,
                timeout=15,
                check=False,
            )
            if result.returncode:
                relative = path.relative_to(ROOT)
                failures.append(f"{relative}:\n{result.stderr or result.stdout}")

        self.assertFalse(failures, "Desktop frontend ES module syntax errors:\n" + "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
