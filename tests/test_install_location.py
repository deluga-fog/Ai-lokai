import json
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
        for name in ('b2_launch.py', 'pick_model.py', 'web_app.py', 'agent.py'):
            with self.subTest(entry_point=name), tempfile.TemporaryDirectory() as tmp:
                result = subprocess.run(
                    [sys.executable, '-I', '-c',
                     "import runpy,sys; runpy.run_path(sys.argv[1], run_name='isolated_import_test')",
                     str(ROOT / name)],
                    cwd=tmp, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_installer_checks_required_runtime_and_keeps_blender_optional(self):
        import ast
        text = (ROOT / '0_INSTALL_ALL.bat').read_text(encoding='utf-8')
        mandatory = {'agent.py', 'web_app.py', 'b2_launch.py', 'B2_START.bat', 'pick_model.py',
                     'runtime_paths.py', 'project_policy.py', 'arena_security.py',
                     'workspace_ops.py', 'workspace_metrics.py', 'desktop_modules.py', 'arena_ledger.py'}
        for name in mandatory:
            with self.subTest(file=name):
                self.assertIn(f'if not exist {name} goto AGENTFAIL', text)
        agent_sections = (
            '__init__.py', 'loader.py', 'terminal_ui.py', 'permissions.py',
            'command_execution.py', 'tools.py', 'web_tools.py', 'model_client.py',
            'prompts.py', 'agent_loop.py', 'tool_calls.py', 'tools_registry.py',
        )
        for name in agent_sections:
            installer_path = 'agent_modules\\' + name
            with self.subTest(agent_section=name):
                self.assertTrue((ROOT / 'agent_modules' / name).is_file())
                self.assertIn(f'if not exist {installer_path} goto AGENTFAIL', text)
        for profile in ('small', 'medium', 'api'):
            installer_path = 'prompts\\' + profile + '.md'
            with self.subTest(prompt_profile=profile):
                self.assertTrue((ROOT / 'prompts' / (profile + '.md')).is_file())
                self.assertIn(f'if not exist {installer_path} goto AGENTFAIL', text)
        desktop = [
            'backend/__init__.py', 'backend/adapter.py', 'backend/model_lifecycle.py',
            'backend/blender_lifecycle.py', 'backend/arena_provider.py', 'backend/credential_store.py',
            'frontend/index.html', 'frontend/app.js', 'frontend/i18n.js',
            'frontend/components/layout.js', 'frontend/components/ui.js', 'frontend/components/wizard.js',
            'frontend/components/work-panel.js', 'frontend/pages/chat.js', 'frontend/pages/sections.js',
            'frontend/services/demo-data.js', 'frontend/services/modules-demo.js',
            'frontend/services/desktop-live.js', 'frontend/state/store.js',
            'frontend/styles/base.css', 'frontend/styles/desktop.css',
            'frontend/styles/main-live.css', 'frontend/vendor/markdown.js',
        ]
        for file in desktop:
            name = ('windows_app/' + file).replace('/', chr(92))
            self.assertIn(f'if not exist {name} goto AGENTFAIL', text)
            self.assertTrue((ROOT / 'windows_app' / file).is_file())
        for name in ('blender_tools.py', 'blender_render.py', 'blender_inspect.py'):
            self.assertNotIn(f'if not exist {name} goto AGENTFAIL', text)
        self.assertIn('Tools [all]: ', text)
        self.assertIn('AI_SELECTED_TOOLS', text)
        self.assertNotIn('echo Selected tools: %AI_SELECTED_TOOLS%', text)
        self.assertIn('validated against the bundled tool manifests', text)
        self.assertIn('install_program_tree', text)
        self.assertIn('tools\\.enabled_tools.json', text)
        for tool_id in agent.TOOL_REGISTRY:
            package = ROOT / 'tools' / tool_id
            with self.subTest(tool_package=tool_id):
                self.assertTrue((package / 'manifest.json').is_file())
                self.assertTrue((package / 'handler.py').is_file())
                self.assertTrue((package / 'tests' / 'test_package.py').is_file())
        # Detect newly introduced project-local top-level imports without freezing
        # the standard-library list; Blender is imported lazily, not at module top.
        for entry in ('agent.py', 'web_app.py', 'b2_launch.py', 'pick_model.py',
                      'runtime_paths.py', 'project_policy.py', 'workspace_ops.py',
                      'workspace_metrics.py', 'arena_security.py'):
            tree = ast.parse((ROOT / entry).read_text(encoding='utf-8'))
            for node in tree.body:
                modules = ([a.name.split('.')[0] for a in node.names] if isinstance(node, ast.Import)
                           else [node.module.split('.')[0]] if isinstance(node, ast.ImportFrom) and node.module else [])
                for module in modules:
                    if (ROOT / (module + '.py')).is_file():
                        self.assertIn(module + '.py', mandatory, f'{entry} imports {module}')

    def test_installer_crlf_and_unpack_preserves_user_files(self):
        data = (ROOT / '0_INSTALL_ALL.bat').read_bytes()
        self.assertNotIn(b'\r\r\n', data)
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))
        text = data.decode('utf-8')
        self.assertIn('set /p "INSTALL_DIR=', text)
        self.assertIn('if not defined INSTALL_DIR set "INSTALL_DIR=D:\\AI_B2"', text)
        self.assertIn('for %%I in ("%INSTALL_DIR%") do set "INSTALL_DIR_ABS=%%~fI"', text)
        preflight = text.index('for %%I in ("%INSTALL_DIR%")')
        create_folder = text.index('mkdir "%INSTALL_DIR%"')
        self.assertLess(preflight, create_folder, 'protected D:\\AI path must be rejected before mkdir')
        self.assertLess(text.index('if /I "%INSTALL_DIR_ABS%"=="D:\\AI"'), create_folder)
        self.assertLess(text.index('if /I "%INSTALL_DIR_ABS:~0,6%"=="D:\\AI\\"'), create_folder)
        self.assertIn('if /I "%CD%"=="D:\\AI" goto UNSUPPORTEDDIR', text)
        self.assertIn('if /I "%CD:~0,6%"=="D:\\AI\\" goto UNSUPPORTEDDIR', text)
        retired = (
            '3_ONE_CLICK_ALL.bat', '2_START_AGENT.bat', 'START_AI.bat', '4_START_ARENA.bat',
            'one_click.py', 'arena_launch.py', 'launcher_common.py', 'web_ui.html',
            'web/static/app.js', 'web/static/app.css',
            'windows_app/frontend/live.html', 'windows_app/frontend/live.js', 'windows_app/frontend/live.css',
        )
        for name in retired:
            with self.subTest(retired=name):
                self.assertNotIn(name, text)
                self.assertFalse((ROOT / name).exists())
        self.assertFalse((ROOT / 'web').exists())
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
            with zipfile.ZipFile(work / 'AI-lokai.zip', 'w') as z:
                z.writestr('AI-lokai-main/agent.py', 'print(123)')
                z.write(ROOT / 'installer_tools.py', 'AI-lokai-main/installer_tools.py')
                z.writestr('AI-lokai-main/.workspace_in_install_dir', 'replace')
                z.writestr('AI-lokai-main/agent_context.bat', 'replace')
                z.writestr('AI-lokai-main/skills/a/MY_NOTES.md', 'replace')
            script = work / 'unpack.py'
            script.write_text('\n'.join(lines) + '\n')
            subprocess.run([sys.executable, str(script)], cwd=root,
                           env={**os.environ, 'AI_INSTALL_TMP': work.name}, check=True, capture_output=True)
            self.assertEqual((root / 'agent.py').read_text(), 'print(123)')
            self.assertEqual((root / 'src' / 'important.txt').read_text(), 'keep')
            self.assertEqual((root / '.workspace_in_install_dir').read_text(), 'keep')
            self.assertEqual((root / 'agent_context.bat').read_text(), 'keep')
            self.assertFalse((root / 'skills/a/MY_NOTES.md').exists())
            enabled = json.loads((root / 'tools' / '.enabled_tools.json').read_text(encoding='utf-8'))
            self.assertEqual(enabled, {'version': 1, 'enabled_tools': []})


if __name__ == '__main__':
    unittest.main()
