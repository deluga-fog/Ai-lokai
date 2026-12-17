"""Tests a read-only path plan, not full runtime relocation or Windows ACLs."""
import tempfile
import os
import subprocess
import sys
import json
import unittest
from pathlib import Path
from windows_app.backend.paths import RuntimePaths


class PathsTests(unittest.TestCase):
    def test_legacy_defaults_and_windows_drive_d_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            planned = RuntimePaths.plan(root, environ={}, platform='nt')
            self.assertEqual(str(planned.workspaces), r'D:\AI\agent_workspace')
            self.assertEqual(planned.chats, root.resolve() / 'chats')
            (root / '.workspace_in_install_dir').touch()
            self.assertEqual(RuntimePaths.plan(root, environ={}, platform='nt').workspaces,
                             root.resolve() / 'agent_workspace')

    def test_explicit_data_unicode_spaces_and_environment_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            program = root / 'readonly программа'
            data = root / 'личные данные'
            chats = root / 'история чатов'
            workspace = root / 'рабочая папка'
            program.mkdir()
            paths = RuntimePaths.plan(program, data=data, environ={
                'AI_CHAT_DIR': str(chats), 'AGENT_WORKSPACE_DIR': str(workspace)}, platform='nt')
            self.assertEqual(paths.chats, chats.resolve())
            self.assertEqual(paths.workspaces, workspace.resolve())
            self.assertEqual(paths.settings, data.resolve())
            self.assertFalse(data.exists())
            self.assertEqual(list(program.iterdir()), [])
            self.assertTrue(all('state' in item for item in paths.preview()))
            self.assertFalse(data.exists())

    def test_actual_agent_uses_explicit_data_without_writing_program_or_migrating(self):
        with tempfile.TemporaryDirectory(prefix='b1 пути ') as tmp:
            data = Path(tmp) / 'личные данные'
            env = dict(os.environ, AI_DATA_DIR=str(data), PYTHONDONTWRITEBYTECODE='1', AI_WORK_MODE='chat')
            env.pop('AI_CHAT_DIR', None)
            env.pop('AGENT_WORKSPACE_DIR', None)
            code = "import json,agent,pick_model; print(json.dumps([str(agent.chat_dir()),str(agent.AGENT_WORKSPACE_DIR),str(agent.MODELS_DIR),str(agent.SKILLS_DIR),str(pick_model.MODELS),str(pick_model.SERVER_LOG_DIR)]))"
            result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True)
            paths = json.loads(result.stdout)
            self.assertEqual(paths, [str(data / 'chats'), str(data / 'agent_workspace'), str(data / 'models'), str(data / 'skills'), str(data / 'models'), str(data / 'server_logs')])
            self.assertFalse(data.exists())

    def test_preview_reports_file_conflict_without_modification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'models').write_text('keep', encoding='utf-8')
            paths = RuntimePaths.plan(root, environ={}, platform='posix')
            models = next(x for x in paths.preview() if x['kind'] == 'models')
            self.assertEqual(models['state'], 'file')
            self.assertTrue(models['conflict'])
            self.assertEqual((root / 'models').read_text(encoding='utf-8'), 'keep')


if __name__ == '__main__': unittest.main()
