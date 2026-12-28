import json
import tempfile
import threading
import unittest
from pathlib import Path

import agent
from web_app import WebManager


class DesktopSettingsTests(unittest.TestCase):
    def test_validation_rejects_nonlocal_and_invalid_generation(self):
        for url in ('http://example.com:5001/v1', 'http://localhost:5001/v1?x=1',
                    'http://localhost:0/v1', 'http://user@localhost:5001/v1'):
            with self.assertRaises(ValueError):
                WebManager._validate_local_connection(url, 'model')
        self.assertEqual(WebManager._validate_local_connection('http://127.0.0.1:5001/v1/', 'model'),
                         ('http://127.0.0.1:5001/v1', 'model'))
        for options in ({'top_p': float('nan')}, {'top_k': True}, {'stream': 1}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                WebManager._validate_generation_options(options)

    def test_persistence_and_busy_guard(self):
        old = agent.DESKTOP_GENERATION_OPTIONS, agent.STREAM, agent.MAX_ANSWER_TOKENS, dict(agent.RUNTIME)
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = WebManager.__new__(WebManager)
                manager.lock = threading.Lock()
                manager.busy = False
                manager.generation_limit_file = Path(directory) / 'generation.json'
                manager.connection_file = Path(directory) / 'connection.json'
                manager.generation_options = {'max_tokens': None, 'temperature': 0.3, 'top_p': 0.9,
                                              'top_k': None, 'repetition_penalty': None, 'stream': True}
                manager.set_generation_options({'top_k': 42, 'stream': False})
                self.assertEqual(json.loads(manager.generation_limit_file.read_text())['top_k'], 42)
                self.assertFalse(agent.STREAM)
                manager.set_local_connection('http://localhost:5001/v1', 'test-model')
                self.assertEqual(json.loads(manager.connection_file.read_text())['model'], 'test-model')
                manager.busy = True
                with self.assertRaises(RuntimeError):
                    manager.set_local_connection('http://localhost:5002/v1', 'other')
                with self.assertRaises(RuntimeError):
                    manager.set_generation_options({'top_k': 1})
        finally:
            agent.DESKTOP_GENERATION_OPTIONS, agent.STREAM, agent.MAX_ANSWER_TOKENS = old[:3]
            agent.RUNTIME.clear(); agent.RUNTIME.update(old[3])

    def test_prompt_profile_persistence_validation_and_busy_guard(self):
        old_runtime = dict(agent.RUNTIME)
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = WebManager.__new__(WebManager)
                manager.lock = threading.RLock()
                manager.busy = manager.voice_busy = manager.blender_busy = False
                manager.prompt_profile_file = Path(directory) / 'prompt-profile.json'
                manager.prompt_profile_override = 'auto'
                manager._local_base_url = 'http://127.0.0.1:5001/v1'
                manager._local_model = 'Qwen3-8B.gguf'

                state = manager.set_prompt_profile('small')
                self.assertEqual(state['configured'], 'small')
                self.assertEqual(state['active'], 'small')
                self.assertEqual(json.loads(manager.prompt_profile_file.read_text()), {'profile': 'small'})
                self.assertEqual(agent.RUNTIME.get('prompt_profile'), 'small')
                self.assertEqual(manager._load_prompt_profile_override(), 'small')

                with self.assertRaises(ValueError):
                    manager.set_prompt_profile('../outside')
                self.assertEqual(json.loads(manager.prompt_profile_file.read_text()), {'profile': 'small'})

                manager.busy = True
                with self.assertRaises(RuntimeError):
                    manager.set_prompt_profile('medium')
                self.assertEqual(json.loads(manager.prompt_profile_file.read_text()), {'profile': 'small'})
        finally:
            agent.RUNTIME.clear(); agent.RUNTIME.update(old_runtime)

    def test_server_parameters_are_removed_and_explicit_limit_retained(self):
        old = agent.WEB_MODE, agent.DESKTOP_GENERATION_OPTIONS
        try:
            agent.WEB_MODE = True
            agent.DESKTOP_GENERATION_OPTIONS = {'max_tokens': None, 'temperature': None, 'top_p': 0.8,
                                                'top_k': 40, 'repetition_penalty': 1.1}
            payload = {'max_tokens': 100, 'temperature': 0.2, 'top_p': 0.9}
            agent._apply_desktop_generation(payload)
            self.assertEqual(payload, {'top_p': 0.8, 'top_k': 40, 'repetition_penalty': 1.1})
            payload = {'max_tokens': 123}
            agent._apply_desktop_generation(payload, explicit_limit=True)
            self.assertEqual(payload['max_tokens'], 123)
        finally:
            agent.WEB_MODE, agent.DESKTOP_GENERATION_OPTIONS = old

class DesktopDataAndWorkspaceTests(unittest.TestCase):
    def test_copy_once_preserves_history_permissions_and_rejects_conflict(self):
        from desktop_data import desktop_data_directory
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp); first = parent/'first'; first.mkdir(); local = parent/'local'; local.mkdir()
            legacy = first/'B2_DATA'; (legacy/'chats').mkdir(parents=True)
            (legacy/'workspaces'/'chat-1').mkdir(parents=True)
            (legacy/'workspaces'/'chat-1'/'file.txt').write_text('attachment')
            old_path = str(legacy/'workspaces'/'chat-1'/'file.txt')
            (legacy/'chats'/'one.json').write_text(json.dumps({'messages':['history'], 'cwd':str(legacy/'workspaces'/'chat-1'),
                                                              'uploaded_files':[{'full_path':old_path}]}), encoding='utf8')
            (legacy/'permissions.json').write_text('{"deny":["Bash(rm *)"]}', encoding='utf8')
            (legacy/'desktop_generation.json').write_text('{"max_tokens":123}', encoding='utf8')
            data = desktop_data_directory(first, {'LOCALAPPDATA':str(local)})
            self.assertEqual((data/'permissions.json').read_text(), (legacy/'permissions.json').read_text())
            self.assertTrue((data/'chats'/'one.json').exists())
            migrated = json.loads((data/'chats'/'one.json').read_text())
            self.assertEqual(migrated['uploaded_files'][0]['full_path'], str(data/'workspaces'/'chat-1'/'file.txt'))
            self.assertEqual(json.loads((legacy/'chats'/'one.json').read_text())['uploaded_files'][0]['full_path'], old_path)
            self.assertTrue((legacy/'chats'/'one.json').exists())
            self.assertEqual(desktop_data_directory(first, {'LOCALAPPDATA':str(local)}), data)
            upgrade=parent/'upgrade'; upgrade.mkdir()
            self.assertEqual(desktop_data_directory(upgrade, {'LOCALAPPDATA':str(local)}), data)
            (upgrade/'B2_DATA').mkdir()
            with self.assertRaises(RuntimeError): desktop_data_directory(upgrade, {'LOCALAPPDATA':str(local)})
            self.assertTrue((data/'permissions.json').exists())

    def test_migrates_metadata_after_legacy_folder_was_copied(self):
        from desktop_data import desktop_data_directory
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); program=root/'new'; legacy=program/'B2_DATA'
            (legacy/'chats').mkdir(parents=True); (legacy/'workspaces'/'chat').mkdir(parents=True)
            (legacy/'workspaces'/'chat'/'image.png').write_bytes(b'image')
            old = root/'old'/'B2_DATA'/'workspaces'/'chat'
            (legacy/'chats'/'chat.json').write_text(json.dumps({'cwd':str(old), 'uploaded_files':[{'full_path':str(old/'image.png')}]}))
            local=root/'local'; local.mkdir()
            destination=desktop_data_directory(program, {'LOCALAPPDATA':str(local)})
            data=json.loads((destination/'chats'/'chat.json').read_text())
            self.assertEqual(data['cwd'],str(destination/'workspaces'/'chat'))
            self.assertEqual(data['uploaded_files'][0]['full_path'],str(destination/'workspaces'/'chat'/'image.png'))

    def test_session_component_restrictions_change_core_availability(self):
        session = {'disabled_components':['web']}
        with agent.session_tool_scope(session):
            self.assertEqual(agent._tool_unavailable_reason('web_search'), 'disabled_for_session')
            self.assertEqual(agent._tool_unavailable_reason('web_fetch'), 'disabled_for_session')
        # Disabling another component never grants web permission.
        with agent.session_tool_scope({'disabled_components':['web', 'coding']}):
            self.assertEqual(agent._tool_unavailable_reason('web_search'), 'disabled_for_session')

    def test_new_chat_workspace_is_per_session_and_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = WebManager.__new__(WebManager)
            manager.lock=threading.RLock(); manager.busy=manager.voice_busy=False
            manager.workspace_settings_file = root/'settings.json'
            selected = root/'selected'; selected.mkdir()
            self.assertEqual(manager.set_default_workspace_root(str(selected)), str(selected))
            self.assertEqual(json.loads(manager.workspace_settings_file.read_text())['root'], str(selected))
            session = agent._new_session(manager.default_workspace_root)
            self.assertEqual(Path(session['cwd']).parent, selected)
            self.assertEqual(agent._prepare_session_workspace(session), Path(session['cwd']))
            self.assertEqual(session['workspace_root'], str(selected))
            with self.assertRaises(ValueError): manager.set_default_workspace_root('relative')
            with self.assertRaises(ValueError): manager.set_default_workspace_root(str(Path(agent.AGENT_DIR)))
            manager.busy=True
            with self.assertRaises(RuntimeError): manager.set_default_workspace_root('')


if __name__ == '__main__':
    unittest.main()
