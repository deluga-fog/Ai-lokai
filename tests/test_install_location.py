import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import agent

ROOT = Path(__file__).resolve().parents[1]


class InstallLocationTests(unittest.TestCase):
    def test_workspace_defaults_and_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(str(agent._default_workspace(root, 'nt')), r'D:\AI\agent_workspace')
            self.assertEqual(agent._default_workspace(root, 'posix'), root / 'agent_workspace')
            (root / '.workspace_in_install_dir').write_text('local')
            self.assertEqual(agent._default_workspace(root, 'nt'), root / 'agent_workspace')

    def test_entry_points_import_in_isolated_python_from_another_directory(self):
        # -I mimics embeddable Python's isolated path: no project directory or PYTHONPATH.
        for name in ('one_click.py', 'pick_model.py', 'web_app.py', 'agent.py'):
            with self.subTest(entry_point=name), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(
                    [sys.executable, '-I', '-c',
                     "import runpy,sys; runpy.run_path(sys.argv[1], run_name='isolated_import_test')",
                     str(ROOT / name)],
                    cwd=tmp, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_installer_crlf_and_unpack_preserves_user_files(self):
        data = (ROOT / '0_INSTALL_ALL.bat').read_bytes()
        self.assertNotIn(b'\r\r\n', data)
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))
        text = data.decode('utf-8')
        self.assertIn('set /p "INSTALL_DIR=', text)
        self.assertIn('if not defined INSTALL_DIR set "INSTALL_DIR=D:\\AI"', text)
        self.assertIn('rd /s /q "%AI_INSTALL_TMP%"', text)
        self.assertIn("installer_import_check", text)
        lines = []
        for line in text.splitlines():
            if line.startswith(('>"%AI_INSTALL_TMP%\\unpack.py" echo ', '>>"%AI_INSTALL_TMP%\\unpack.py" echo ')):
                lines.append(line.split(' echo ', 1)[1])
        self.assertTrue(lines)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / 'ai_install_test'
            work.mkdir()
            (root / 'src').mkdir()
            (root / 'src' / 'important.txt').write_text('keep')
            (root / '.workspace_in_install_dir').write_text('keep')
            (root / 'agent_context.bat').write_text('keep')
            with zipfile.ZipFile(work / 'Ai-lokai.zip', 'w') as z:
                z.writestr('Ai-lokai-main/agent.py', 'print(123)')
                z.writestr('Ai-lokai-main/.workspace_in_install_dir', 'replace')
                z.writestr('Ai-lokai-main/agent_context.bat', 'replace')
                z.writestr('Ai-lokai-main/skills/a/MY_NOTES.md', 'replace')
            script = work / 'unpack.py'
            script.write_text('\n'.join(lines) + '\n')
            subprocess.run([sys.executable, str(script)], cwd=root,
                           env={**os.environ, 'AI_INSTALL_TMP': work.name}, check=True, capture_output=True)
            self.assertEqual((root / 'agent.py').read_text(), 'print(123)')
            self.assertEqual((root / 'src' / 'important.txt').read_text(), 'keep')
            self.assertEqual((root / '.workspace_in_install_dir').read_text(), 'keep')
            self.assertEqual((root / 'agent_context.bat').read_text(), 'keep')
            self.assertFalse((root / 'skills/a/MY_NOTES.md').exists())


if __name__ == '__main__':
    unittest.main()
