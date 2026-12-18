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

    def test_legacy_ipc_and_permissions_remain_shared_and_not_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / 'separate data'
            env = dict(os.environ, AI_DATA_DIR=str(data), PYTHONDONTWRITEBYTECODE='1', AI_WORK_MODE='chat')
            env.pop('AI_PERMISSIONS', None)
            code = """import json,agent,pick_model,one_click,web_app
print(json.dumps({
 'pid':[str(agent.AGENT_PID_FILE),str(pick_model.AGENT_PID_FILE),str(one_click.AGENT_PID)],
 'review':[str(agent.REVIEWER_CONFIG_FILE),str(pick_model.REVIEWER_CONFIG_FILE),str(one_click.REVIEWER_CONFIG)],
 'primary':[str(agent.PRIMARY_SERVER_STATE_FILE),str(pick_model.PRIMARY_STATE_FILE),str(agent.RUNTIME_PATHS.legacy_file('primary_server.conf'))],
 'vision':[str(agent.VISION_MODE_FILE),str(pick_model.VISION_FILE)],
 'permission':str(agent.PERMISSIONS_FILE), 'program':str(agent.AGENT_DIR),
 'snapshot':str(agent.SNAP_DIR)
}))"""
            result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True)
            values = json.loads(result.stdout)
            for name in ('pid', 'review', 'primary', 'vision'):
                self.assertEqual(len(set(values[name])), 1, (name, values[name]))
            self.assertEqual(Path(values['permission']), Path(values['program']) / 'permissions.json')
            self.assertEqual(Path(values['snapshot']), data / 'snapshots')
            self.assertFalse(data.exists())
            env['AI_PERMISSIONS'] = str(data / 'explicit-rules.json')
            result = subprocess.run([sys.executable, '-c', 'import agent; print(agent.PERMISSIONS_FILE)'],
                                    env=env, capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.strip(), str(data / 'explicit-rules.json'))
            self.assertFalse(data.exists())

    def test_legacy_file_rejects_unexpected_path(self):
        paths = RuntimePaths.plan(Path('/tmp'), environ={})
        with self.assertRaises(ValueError):
            paths.legacy_file('../escape')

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
