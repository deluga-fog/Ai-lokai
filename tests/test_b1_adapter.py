"""Sequential adapter tests. The real agent loop runs with synthetic model replies."""
import os
import copy
import base64
import json
import tempfile
import threading
import time
import struct
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import agent
import pick_model
import web_app
from windows_app.backend.adapter import BackendAdapter, API_VERSION


def _write_gguf_header(path: Path, version: int = 3):
    path.write_bytes(b'GGUF' + struct.pack('<I', version) + b'fixture header only')


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='b1-adapter-')
        root = Path(self.tmp.name)
        self.patches = [
            mock.patch.dict(os.environ, {'AI_CHAT_DIR': str(root / 'chats')}),
            mock.patch.object(agent, 'PERMISSIONS_FILE', root / 'permissions.json'),
            mock.patch.object(agent, 'DEFAULT_CHAT_MODE_FILE', root / 'default-chat-mode.txt'),
            mock.patch.object(agent, 'AGENT_WORKSPACE_DIR', root / 'workspaces'),
            mock.patch.object(agent, 'WEB_MODE', False),
            mock.patch.object(agent, 'WEB_EVENT_HOOK', None),
            mock.patch.object(agent, 'WEB_PERMISSION_HANDLER', None),
            mock.patch.object(agent, 'WEB_CANCEL_EVENT', threading.Event()),
            mock.patch.object(agent, '_INTERRUPTED', {'flag': False, 'reason': ''}),
            mock.patch.object(agent, 'INJECT', {'buf':bytearray(), 'queue':[], 'cut':False, 'was_cut':False, 'after_cr':False}),
            mock.patch.object(agent, 'RUNTIME', {}),
            mock.patch.object(agent, '_restart_requested', return_value=False),
            mock.patch.object(agent, '_set_agent_activity'),
            mock.patch.object(agent, '_compact_history', return_value=0),
            mock.patch.object(agent, '_auto_compact', return_value=''),
        ]
        for patch in self.patches:
            patch.start()
        self.manager = web_app.WebManager()
        self.manager.model_readiness = lambda: {'ready': True, 'message': 'fake'}
        self.adapter = BackendAdapter(self.manager)
        # These legacy adapter tests exercise tools/policies; Chat-mode behavior has
        # dedicated coverage in test_chat_agent_modes.py and is now the default.
        self.adapter.set_default_interaction_mode('Agent')
        self.adapter.set_session_interaction_mode(str(self.manager.session['id']), 'Agent')

    def tearDown(self):
        self.manager.close()
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def wait_turn(self):
        thread = self.manager.turn_thread
        if thread:
            thread.join(5)
            self.assertFalse(thread.is_alive(), 'turn did not finish')

    def test_history_rename_delete_preserve_workspace_and_reject_invalid_ids(self):
        sid = self.adapter.state()['state']['session_id']
        workspace = Path(self.manager.session['cwd'])
        (workspace / 'keep.txt').write_text('keep', encoding='utf-8')
        self.assertTrue(self.adapter.rename_session(sid, ' Первый чат ')['ok'])
        self.assertEqual(agent.load_session(sid)['title'], 'Первый чат')
        self.assertEqual(next(m for m in self.adapter.sessions()['sessions'] if m['id'] == sid)['title'], 'Первый чат')
        self.assertFalse(self.adapter.rename_session(sid, '')['ok'])
        self.assertFalse(self.adapter.rename_session('../outside', 'bad')['ok'])
        other = self.adapter.create_history_session()['state']['session_id']
        self.assertEqual(agent.load_session(other)['title'], 'Новый чат')
        self.assertTrue(self.adapter.rename_session(other, 'Второй')['ok'])
        self.assertTrue(self.adapter.select_session(sid)['ok'])
        self.manager.busy = True
        self.assertFalse(self.adapter.delete_session(sid)['ok'])
        self.manager.busy = False
        self.assertTrue(self.adapter.delete_session(sid)['ok'])
        self.assertNotEqual(self.adapter.state()['state']['session_id'], sid)
        self.assertFalse((agent.chat_dir() / (sid + '.json')).exists())
        self.assertEqual((workspace / 'keep.txt').read_text(encoding='utf-8'), 'keep')
        self.assertFalse(self.adapter.delete_session('../outside')['ok'])
        self.assertTrue(self.adapter.select_session(other)['ok'])
        self.assertEqual(agent.load_session(other)['title'], 'Второй')

    def test_archiving_persists_metadata_and_keeps_the_full_chat_history(self):
        session_id = self.adapter.state()['state']['session_id']
        workspace = Path(self.manager.session['cwd'])
        (workspace / 'archive-keeps-workspace.txt').write_text('keep', encoding='utf-8')
        messages = [
            {'role':'user','content':'first archived question'},
            {'role':'assistant','content':'first archived answer'},
            {'role':'user','content':'second archived question'},
            {'role':'assistant','content':'second archived answer'},
        ]
        self.manager.session['title'] = 'Archive persistence fixture'
        self.manager.session['messages'].extend(messages)
        self.assertTrue(agent.save_session(self.manager.session))

        archived = self.adapter.set_session_archived(session_id, True)
        self.assertTrue(archived['ok'], archived)
        metadata = next(item for item in self.adapter.sessions()['sessions'] if item['id'] == session_id)
        self.assertTrue(metadata['archived'])
        reloaded = agent.load_session(session_id)
        self.assertTrue(reloaded['archived'], 'archive state must survive a fresh disk load')
        self.assertEqual([message for message in reloaded['messages'] if message.get('role') != 'system'], messages,
                         'archiving must preserve every user and assistant message in order')
        self.assertEqual((workspace / 'archive-keeps-workspace.txt').read_text(encoding='utf-8'), 'keep',
                         'archiving must not delete or move the chat workspace')
        stored = json.loads((agent.chat_dir() / f'{session_id}.json').read_text(encoding='utf-8'))
        self.assertIs(stored['archived'], True)

        self.assertTrue(self.adapter.set_session_archived(session_id, False)['ok'])
        metadata = next(item for item in self.adapter.sessions()['sessions'] if item['id'] == session_id)
        self.assertFalse(metadata['archived'])
        self.assertFalse(agent.load_session(session_id).get('archived', False))

        empty_id = self.adapter.create_session()['state']['session_id']
        empty_path = agent.chat_dir() / f'{empty_id}.json'
        self.assertFalse(empty_path.exists(), 'a fresh empty chat is not persisted before archive')
        self.assertTrue(self.adapter.set_session_archived(empty_id, True)['ok'])
        self.assertTrue(empty_path.exists(), 'archiving an otherwise empty chat must persist its status')
        self.assertTrue(agent.load_session(empty_id)['archived'])
        next_id = self.adapter.create_session()['state']['session_id']
        self.assertNotEqual(next_id, empty_id, 'a new empty chat must not recycle an archived empty chat')

    def test_workspace_browser_is_read_only_scoped_bounded_and_skips_sensitive_paths(self):
        sid = self.adapter.state()['state']['session_id']
        workspace = Path(self.manager.session['cwd'])
        nested = workspace / 'docs'
        nested.mkdir(parents=True)
        (nested / 'notes.txt').write_text('workspace preview sentinel', encoding='utf-8')
        (workspace / '.env').write_text('PRIVATE-KEY-SENTINEL', encoding='utf-8')
        (workspace / '.env.production.local').write_text('PRIVATE-PROD-SENTINEL', encoding='utf-8')
        (workspace / 'large.txt').write_text('x' * (agent.workspace_ops.WORKSPACE_PREVIEW_MAX_BYTES + 20), encoding='utf-8')
        (workspace / 'binary.dat').write_bytes(b'\x00\x01binary')
        snapshots = workspace / '.agent_snapshots' / '123' / 'files'
        snapshots.mkdir(parents=True)
        (snapshots / 'private.txt').write_text('internal snapshot', encoding='utf-8')
        outside = Path(self.tmp.name) / 'outside.txt'
        outside.write_text('outside sentinel', encoding='utf-8')
        outside_dir = Path(self.tmp.name) / 'outside-workspace'
        outside_dir.mkdir()
        (outside_dir / 'outside-secret.txt').write_text('not in the chat', encoding='utf-8')
        linked = workspace / 'linked.txt'
        linked_dir = workspace / 'linked-dir'
        workspace_alias = Path(self.tmp.name) / 'workspace-alias'
        try:
            linked.symlink_to(outside)
            linked_dir.symlink_to(outside_dir, target_is_directory=True)
            workspace_alias.symlink_to(workspace, target_is_directory=True)
        except (OSError, NotImplementedError):
            linked = linked_dir = workspace_alias = None

        inventory = self.adapter.workspace_files(sid)
        self.assertTrue(inventory['ok'], inventory)
        paths = {item['path'] for item in inventory['files']}
        self.assertEqual(paths & {'docs/notes.txt', 'large.txt', 'binary.dat'},
                         {'docs/notes.txt', 'large.txt', 'binary.dat'})
        self.assertFalse(any('.env' in path or '.agent_snapshots' in path or path.startswith(('linked.txt', 'linked-dir/')) for path in paths))
        self.assertNotIn(str(workspace), json.dumps(inventory))
        if workspace_alias is not None:
            with self.assertRaises(agent.workspace_ops.WorkspaceError):
                agent.workspace_ops.list_workspace_files(workspace_alias)
        limited = agent.workspace_ops.list_workspace_files(workspace, max_files=1)
        self.assertEqual(len(limited['files']), 1)
        self.assertTrue(limited['truncated'])
        self.assertLessEqual(limited['scanned_entries'], 5000)
        note = self.adapter.workspace_file(sid, 'docs/notes.txt')
        self.assertTrue(note['ok'], note)
        self.assertEqual(note['file']['text'], 'workspace preview sentinel')
        self.assertTrue(note['read_only'])
        large = self.adapter.workspace_file(sid, 'large.txt')
        self.assertTrue(large['ok'], large)
        self.assertTrue(large['file']['truncated'])
        self.assertEqual(len(large['file']['text']), agent.workspace_ops.WORKSPACE_PREVIEW_MAX_BYTES)
        for path in ('../outside.txt', '.env', '.agent_snapshots/123/files/private.txt', 'binary.dat'):
            self.assertFalse(self.adapter.workspace_file(sid, path)['ok'], path)
        if linked is not None:
            self.assertFalse(self.adapter.workspace_file(sid, 'linked.txt')['ok'])
        self.assertFalse(self.adapter.workspace_files('../other-session')['ok'])
        self.assertTrue(self.adapter.rename_session(sid, 'Workspace browser test')['ok'])

        other = self.adapter.create_history_session()['state']['session_id']
        self.assertNotEqual(other, sid)
        self.assertEqual(self.adapter.workspace_files(other)['files'], [])
        self.assertFalse(self.adapter.workspace_files(sid)['ok'])
        self.assertFalse(self.adapter.workspace_file(sid, 'docs/notes.txt')['ok'])
        selected = self.adapter.select_session(sid)
        self.assertTrue(selected['ok'], selected)
        self.assertEqual(self.adapter.workspace_file(sid, 'docs/notes.txt')['file']['text'],
                         'workspace preview sentinel')
        self.assertEqual((nested / 'notes.txt').read_text(encoding='utf-8'), 'workspace preview sentinel')

    def test_desktop_skill_inventory_reads_registered_docs_not_user_notes(self):
        root = Path(self.tmp.name) / 'skills'
        folder = root / 'run_command'
        folder.mkdir(parents=True)
        (folder / 'SKILL.md').write_text('# Safe skill\n<img src=x onerror=alert(1)>', encoding='utf-8')
        (folder / 'MY_NOTES.md').write_text('PRIVATE-NOTES-SENTINEL', encoding='utf-8')
        with mock.patch.object(agent, 'SKILLS_DIR', root):
            response = self.adapter.skills()
            self.assertTrue(response['ok'], response)
            item = next(skill for skill in response['skills'] if skill['id'] == 'run_command')
            self.assertTrue(item['available'])
            self.assertTrue(item['notes_available'])
            self.assertEqual(response['notes_content'], 'not_read')
            self.assertNotIn('PRIVATE-NOTES-SENTINEL', json.dumps(response))
            document = self.adapter.skill_document('run_command')
            self.assertTrue(document['ok'], document)
            self.assertIn('<img src=x', document['document']['text'])
            self.assertNotIn('PRIVATE-NOTES-SENTINEL', document['document']['text'])
            self.assertFalse(self.adapter.skill_document('../permissions')['ok'])
            oversized = folder / 'SKILL.md'
            oversized.write_text('x' * (64 * 1024 + 10), encoding='utf-8')
            limited = self.adapter.skill_document('run_command')
            self.assertTrue(limited['ok'])
            self.assertTrue(limited['document']['truncated'])
            self.assertEqual(len(limited['document']['text']), 64 * 1024)
            outside = Path(self.tmp.name) / 'outside-skill.md'
            outside.write_text('must not read', encoding='utf-8')
            oversized.unlink()
            try:
                oversized.symlink_to(outside)
            except OSError:
                return
            self.assertFalse(self.adapter.skill_document('run_command')['ok'])
            self.assertFalse(next(skill for skill in self.adapter.skills()['skills']
                                 if skill['id'] == 'run_command')['available'])

    def test_global_module_disable_hides_instructions_skills_and_direct_calls(self):
        from desktop_modules import DesktopModuleManager

        data_root = Path(self.tmp.name) / 'desktop-data'
        modules = DesktopModuleManager(data_root)
        modules.set_enabled('coding', False, confirmed=True)
        skill_root = Path(self.tmp.name) / 'skills-disabled'
        for skill_id in ('run_command', 'run_tests'):
            folder = skill_root / skill_id
            folder.mkdir(parents=True)
            (folder / 'SKILL.md').write_text(f'# {skill_id} secret instruction', encoding='utf-8')

        workspace = Path(self.manager.session['cwd'])
        preserved = workspace / 'keep-after-module-toggle.txt'
        preserved.write_text('chat workspace data', encoding='utf-8')
        history_before = copy.deepcopy(self.manager.session['messages'])
        with mock.patch.object(agent, 'SKILLS_DIR', skill_root), \
             mock.patch.object(agent, 'DESKTOP_COMPONENT_DISABLED', modules.is_disabled):
            report = self.adapter.capabilities()
            self.assertNotIn('run_command', report['tools'])
            self.assertNotIn('run_tests', report['tools'])
            unavailable = {item['id']: item for item in report['capabilities']
                           if item.get('id') in {'run_command', 'run_tests'}}
            self.assertEqual(set(unavailable), {'run_command', 'run_tests'})
            for item in unavailable.values():
                self.assertFalse(item['available'])
                self.assertEqual(item['unavailable_reason'], 'disabled_globally')
                self.assertNotIn('schema', item)
                self.assertNotIn('instructions', item)

            skills = self.adapter.skills()
            self.assertTrue(skills['ok'], skills)
            self.assertFalse({'run_command', 'run_tests'} & {item['id'] for item in skills['skills']})
            self.assertNotIn('secret instruction', json.dumps(skills))
            self.assertFalse(self.adapter.skill_document('run_command')['ok'])

            with agent.session_tool_scope(self.manager.session):
                schema_names = {item['function']['name'] for item in agent._tools_schema_for_mode()}
                self.assertFalse({'run_command', 'run_tests'} & schema_names)
                prompt = agent.system_prompt_for_workspace(workspace)
                for tool_id in ('run_command', 'run_tests'):
                    self.assertNotIn(tool_id, prompt)
                    self.assertNotIn(agent.TOOL_REGISTRY[tool_id].instructions, prompt)
                self.assertNotIn('secret instruction', prompt)
                with mock.patch.object(agent, 'tool_run_command') as handler:
                    result = agent.run_tool({'name':'run_command', 'args':{'command':'echo must not run'}}, False, workspace)
                    self.assertIn('отключён', result)
                    handler.assert_not_called()

        self.assertEqual(self.manager.session['messages'], history_before)
        self.assertEqual(preserved.read_text(encoding='utf-8'), 'chat workspace data')

    def test_desktop_permission_editor_only_makes_restrictive_changes(self):
        policy_file = Path(agent.PERMISSIONS_FILE)
        policy_file.parent.mkdir(parents=True, exist_ok=True)
        policy_file.write_text(json.dumps({'allow':['class:delete'], 'ask':[], 'deny':[]}), encoding='utf-8')
        self.assertEqual(agent.permission_decision('rm target.txt', Path(self.tmp.name))[0], 'allow')
        revoked = self.adapter.update_permission_policy('revoke_allow', '', 'class:delete')
        self.assertTrue(revoked['ok'], revoked)
        self.assertEqual(agent.permission_decision('rm target.txt', Path(self.tmp.name))[0], 'ask')
        asks = self.adapter.update_permission_policy('add_restriction', 'ask', 'class:delete')
        self.assertTrue(asks['ok'], asks)
        self.assertEqual(agent.permission_decision('rm target.txt', Path(self.tmp.name))[0], 'ask')
        ask_file_before = policy_file.read_text(encoding='utf-8')
        self.assertFalse(self.adapter.update_permission_policy('remove_restriction', 'ask', 'class:delete')['ok'])
        self.assertEqual(policy_file.read_text(encoding='utf-8'), ask_file_before)
        restricted = self.adapter.update_permission_policy('add_restriction', 'deny', 'class:net')
        self.assertTrue(restricted['ok'], restricted)
        self.assertIn('class:net', restricted['permission_policy']['deny'])
        self.assertEqual(agent.permission_decision('curl https://example.invalid')[0], 'deny')
        self.assertEqual(agent.permission_decision('rm -rf /')[0], 'deny')
        before = policy_file.read_text(encoding='utf-8')
        self.assertFalse(self.adapter.update_permission_policy('add_restriction', 'allow', 'class:net')['ok'])
        self.assertEqual(policy_file.read_text(encoding='utf-8'), before)
        self.manager.busy = True
        self.assertFalse(self.adapter.update_permission_policy('add_restriction', 'deny', 'class:write')['ok'])
        self.manager.busy = False
        self.assertEqual(policy_file.read_text(encoding='utf-8'), before)
        policy_file.write_text('{broken', encoding='utf-8')
        self.assertFalse(self.adapter.update_permission_policy('add_restriction', 'deny', 'class:write')['ok'])
        self.assertEqual(policy_file.read_text(encoding='utf-8'), '{broken')

    def test_desktop_vision_attachment_and_project_gate_in_model_call(self):
        sid = self.adapter.state()['state']['session_id']
        png = b'\x89PNG\r\n\x1a\nsynthetic-image'
        uploaded = self.manager.upload_files([{'name':'image.png', 'data':png}], expected_session_id=sid)
        record = uploaded['files'][0]
        captured = []
        def fake(_base, _model, messages, **_kwargs):
            captured.append((list(agent._tools_schema_for_mode()), messages[-1]['content']))
            return 'synthetic answer'
        with mock.patch.object(agent, 'project_data_root', return_value=Path(self.tmp.name)), \
             mock.patch.object(agent, 'call_model', side_effect=fake), \
             mock.patch.object(agent, 'is_vision_enabled', return_value=True):
            project = self.adapter.create_project(['web', 'coding'])['project_id']
            self.assertTrue(self.adapter.assign_project(sid, project)['ok'])
            image = {'name':record['actual_name'], 'full_path':record['full_path'],
                     'type':'image/png', 'data':base64.b64encode(png).decode('ascii')}
            result = self.adapter.send(sid, 'vision request', images=[image],
                                       attachments=[{'name':record['actual_name'], 'full_path':record['full_path']}])
            self.assertTrue(result['ok'], result)
            self.wait_turn()
        schemas, content = captured[0]
        names = {item['function']['name'] for item in schemas}
        self.assertNotIn('web_search', names)
        self.assertNotIn('run_command', names)
        self.assertIn('image.png', content[0]['text'])
        self.assertEqual(base64.b64decode(content[1]['image_url']['url'].split(',',1)[1]), png)

    def test_second_manager_cannot_replace_core_owner(self):
        original = agent.WEB_EVENT_HOOK
        runtime = dict(agent.RUNTIME)
        with self.assertRaises(RuntimeError):
            web_app.WebManager()
        self.assertEqual(agent.WEB_EVENT_HOOK, original)
        self.assertEqual(agent.RUNTIME, runtime)
        self.manager.close()
        replacement = web_app.WebManager()
        replacement.close()

    def test_two_sequential_sessions_and_events(self):
        a = self.adapter.state()['state']['session_id']
        def fake(*args, **kwargs):
            agent._ui_event('assistant_delta', text='synthetic')
            return 'Синтетический ответ'
        with mock.patch.object(agent, 'call_model', side_effect=fake):
            first = self.adapter.send(a, 'сообщение А')
            self.assertTrue(first['ok'], first)
            self.assertIsInstance(first['event_cursor'], int)
            self.wait_turn()
            events_a = self.adapter.events(a, first['request_id'])['events']
            self.assertTrue(any(e['type'] == 'assistant_delta' for e in events_a))
            terminals = [e for e in events_a if e['type'] == 'turn_done']
            self.assertEqual(len(terminals), 1)
            self.assertEqual(terminals[0]['status'], 'completed')
            self.assertEqual(terminals[0]['finish_reason'], 'unknown')
            self.assertFalse(terminals[0]['history_recovery'])
            self.assertEqual([m['role'] for m in terminals[0]['turn_messages']], ['user', 'assistant'])
            b = self.adapter.create_session()['state']['session_id']
            self.assertNotEqual(a, b)
            self.assertFalse(self.adapter.history(a)['ok'])
            second = self.adapter.send(b, 'сообщение Б')
            self.assertTrue(second['ok'], second)
            self.wait_turn()
            history_b = str(self.adapter.history(b)['messages'])
            self.assertIn('сообщение Б', history_b)
            self.assertNotIn('сообщение А', history_b)
            self.assertEqual(self.adapter.events(b, first['request_id'])['events'], [])
            self.assertTrue(self.adapter.select_session(a)['ok'])
            history_a = str(self.adapter.history(a)['messages'])
            self.assertIn('сообщение А', history_a)
            self.assertNotIn('сообщение Б', history_a)
            self.assertFalse(self.adapter.send(b, 'не туда')['ok'])
        self.assertEqual(self.adapter.capabilities()['api_version'], API_VERSION)

    def test_shared_project_policy_and_assignment_persist(self):
        root = Path(self.tmp.name)
        with mock.patch.object(agent, 'project_data_root', return_value=root):
            a = self.adapter.state()['state']['session_id']
            project = self.adapter.create_project(['web'])
            self.assertTrue(project['ok'], project)
            pid = project['project_id']
            self.assertTrue(self.adapter.assign_project(a, pid)['ok'])
            self.assertNotIn('web_search', self.adapter.capabilities()['tools'])
            b = self.adapter.create_session()['state']['session_id']
            self.assertIn('web_search', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.assign_project(b, pid)['ok'])
            self.assertTrue(self.adapter.update_project(pid, ['coding'])['ok'])
            self.assertNotIn('run_command', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.select_session(a)['ok'])
            self.assertNotIn('run_command', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.assign_project(a, None)['ok'])
            self.assertNotIn('project_id', agent.load_session(a))
            self.assertTrue(self.adapter.select_session(b)['ok'])
            self.assertNotIn('run_command', self.adapter.capabilities()['tools'])
            self.manager.busy = True
            try:
                self.assertFalse(self.adapter.update_project(pid, [])['ok'])
                self.assertFalse(self.adapter.assign_project(b, None)['ok'])
            finally:
                self.manager.busy = False

    def test_workspace_policy_only_narrows_session_and_survives_reload(self):
        session = self.adapter.state()['state']['session_id']
        self.assertTrue(self.adapter.set_project_disabled_components(session, ['coding'])['ok'])
        self.assertTrue(self.adapter.set_session_disabled_components(session, ['web'])['ok'])
        report = self.adapter.capabilities()
        self.assertNotIn('run_command', report['tools'])
        self.assertNotIn('web_search', report['tools'])
        data = agent.load_session(session)
        self.assertEqual(data['project_disabled_components'], ['coding'])
        self.assertEqual(data['disabled_components'], ['web'])
        with agent.session_tool_scope(data):
            self.assertNotIn('run_command', [s['function']['name'] for s in agent._tools_schema_for_mode()])
            with mock.patch.object(agent, 'tool_run_command') as handler:
                self.assertIn('отключён', agent.run_tool({'name':'run_command','args':{'command':'echo no'}}, False))
                handler.assert_not_called()
        self.assertTrue(self.adapter.set_session_disabled_components(session, [])['ok'])
        self.assertNotIn('run_command', self.adapter.capabilities()['tools'])
        self.assertIn('web_search', self.adapter.capabilities()['tools'])
        self.assertFalse(self.adapter.set_project_disabled_components(session, ['invalid'])['ok'])
        other = self.adapter.create_session()['state']['session_id']
        self.assertNotEqual(other, session)
        self.assertIn('run_command', self.adapter.capabilities()['tools'])
        self.assertTrue(self.adapter.select_session(session)['ok'])
        self.assertNotIn('run_command', self.adapter.capabilities()['tools'])

    def test_session_blender_restriction_is_persistent_and_scoped_to_turn(self):
        a = self.adapter.state()['state']['session_id']
        observed = []
        def model(_base, _model, messages, **kwargs):
            prompt = messages[0]['content']
            schemas = [s['function']['name'] for s in agent._tools_schema_for_mode()]
            direct = None
            if 'blender' not in schemas:
                direct = agent.run_tool({'name':'blender', 'args':{'action':'versions'}}, False)
            observed.append((prompt, schemas, direct))
            return 'synthetic final answer'
        with mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=True), \
             mock.patch.object(agent, 'call_model', side_effect=model), \
             mock.patch.object(agent, '_load_blender_component') as loader:
            self.assertIn('blender', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.send(a, 'first')['ok'])
            self.wait_turn()
            b = self.adapter.create_session()['state']['session_id']
            result = self.adapter.set_session_disabled_components(b, ['blender'])
            self.assertTrue(result['ok'], result)
            self.assertNotIn('blender', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.send(b, 'second')['ok'])
            self.wait_turn()
            self.assertIn('blender', observed[0][1])
            self.assertIn('Режим Blender: инструмент blender', observed[0][0])
            self.assertNotIn('blender', observed[1][1])
            self.assertNotIn('Режим Blender: инструмент blender', observed[1][0])
            self.assertIn('отключён для этой сессии', observed[1][2])
            loader.assert_not_called()
            self.assertTrue(self.adapter.select_session(a)['ok'])
            self.assertIn('blender', self.adapter.capabilities()['tools'])
            self.assertTrue(self.adapter.select_session(b)['ok'])
            self.assertNotIn('blender', self.adapter.capabilities()['tools'])

    def test_invalid_session_restrictions_fail_closed_and_do_not_modify_globals(self):
        with mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=True):
            self.assertTrue(agent._tool_available('blender'))
            with agent.session_tool_scope({'disabled_components': 'invalid'}):
                self.assertFalse(agent._tool_available('blender'))
                self.assertIn('отключён', agent.tool_blender({'action':'versions'}))
            self.assertTrue(agent._tool_available('blender'))

    def test_session_tool_scope_is_thread_local_and_resets_after_exception(self):
        barrier = threading.Barrier(2)
        observed = {}
        def worker(name, disabled):
            try:
                with agent.session_tool_scope({'disabled_components': disabled}):
                    barrier.wait(3)
                    observed[name] = agent._tool_available('blender')
                    raise RuntimeError('synthetic')
            except RuntimeError:
                observed[name + '_after'] = agent._tool_available('blender')
        with mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=True):
            threads = [threading.Thread(target=worker, args=('enabled', [])),
                       threading.Thread(target=worker, args=('disabled', ['blender']))]
            for t in threads: t.start()
            for t in threads: t.join(5)
            self.assertFalse(any(t.is_alive() for t in threads))
            self.assertEqual(observed, {'enabled':True, 'disabled':False,
                                        'enabled_after':True, 'disabled_after':True})

    def test_stale_send_skips_readiness_for_invalid_session(self):
        with mock.patch.object(self.manager, 'model_readiness') as readiness:
            self.assertFalse(self.adapter.send('wrong-session', 'text')['ok'])
            readiness.assert_not_called()

    def test_local_model_catalog_is_read_only_filters_unsafe_and_non_gguf_entries(self):
        root = Path(self.tmp.name) / 'models'
        root.mkdir()
        model = root / 'Qwen3VL-4B-Instruct-Q4_K_M.gguf'
        projector = root / 'mmproj-Qwen3VL-4B-Instruct-F16.gguf'
        _write_gguf_header(model)
        _write_gguf_header(projector, 2)
        (root / 'empty.gguf').write_bytes(b'')
        (root / 'not-a-model.gguf').write_bytes(b'fixture-not-gguf')
        (root / 'future.gguf').write_bytes(b'GGUF' + struct.pack('<I', 99))
        (root / 'invalid-version.gguf').write_bytes(b'GGUF' + struct.pack('<I', 0))
        outside = Path(self.tmp.name) / 'outside.gguf'
        _write_gguf_header(outside)
        picker_home = Path(self.tmp.name) / 'picker-home'
        picker_home.mkdir()
        last_model = picker_home / 'last_model.txt'
        last_model.write_text(model.name, encoding='utf-8')
        (picker_home / 'agent_context.bat').write_text('@set "AI_CONTEXT=6144"\n', encoding='utf-8')
        try:
            (root / 'linked.gguf').symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        with (mock.patch.object(pick_model, 'MODELS', root),
              mock.patch.object(pick_model, 'LAST', last_model),
              mock.patch.object(pick_model, 'ROOT', picker_home)):
            result = self.adapter.local_models()
        self.assertTrue(result['ok'], result)
        self.assertEqual([item['name'] for item in result['models']], ['future.gguf', model.name])
        self.assertFalse(result['models'][0]['metadata_supported'])
        self.assertTrue(result['models'][1]['metadata_supported'])
        self.assertTrue(result['models'][1]['has_matching_projector'])
        self.assertEqual(result['last_selected_name'], model.name)
        self.assertEqual(result['models'][1]['default_context_tokens'], 6144)
        self.assertEqual([item['name'] for item in result['projectors']], [projector.name])
        expected_ignored = {'empty', 'invalid_header', 'unsupported_version'}
        if (root / 'linked.gguf').is_symlink():
            expected_ignored.add('reparse_point')
            linked_diagnostic = next(item for item in result['ignored'] if item['name'] == 'linked.gguf')
            self.assertIn('ссылк', linked_diagnostic['diagnostic'].casefold())
        self.assertEqual({item['reason'] for item in result['ignored']}, expected_ignored)
        self.assertEqual(result['ignored_by_reason']['empty'], 1)
        self.assertFalse(result['diagnostics_truncated'])
        self.assertEqual(result['models_directory'], str(root))
        self.assertTrue(result['read_only'])

    def test_local_model_catalog_ignores_zero_direntry_ids_and_supports_unicode_names(self):
        from windows_app.backend import adapter as adapter_module

        root = Path(self.tmp.name) / 'модели с пробелом'
        root.mkdir()
        model = root / '模型 空格-Q4.gguf'
        _write_gguf_header(model)
        class ZeroIdEntry:
            name = model.name
            stat_calls = 0
            def stat(self, *args, **kwargs):
                self.stat_calls += 1
                return type('ZeroStat', (), {'st_dev': 0, 'st_ino': 0,
                                             'st_size': model.stat().st_size,
                                             'st_mode': model.stat().st_mode})()
        zero_id_entry = ZeroIdEntry()
        class Listing:
            def __init__(self): self.entries = iter([zero_id_entry])
            def __enter__(self): return self
            def __iter__(self): return self.entries
            def __exit__(self, *_args): return False
        picker_home = Path(self.tmp.name) / 'picker-home-unicode'
        picker_home.mkdir()
        with (mock.patch.object(pick_model, 'MODELS', root),
              mock.patch.object(pick_model, 'LAST', picker_home / 'last_model.txt'),
              mock.patch.object(pick_model, 'ROOT', picker_home),
              mock.patch.object(adapter_module.os, 'scandir', return_value=Listing())):
            result = self.adapter.local_models()
        self.assertTrue(result['ok'], result)
        self.assertEqual([item['name'] for item in result['models']], [model.name])
        self.assertEqual(result['models'][0]['size_bytes'], model.stat().st_size)
        self.assertEqual(zero_id_entry.stat_calls, 0, 'catalog should use a fresh path stat and descriptor identity')
        self.assertEqual(result['ignored_count'], 0)
        self.assertEqual(model.read_bytes()[:4], b'GGUF')

    def test_local_model_catalog_scans_twelve_entries_into_six_models_and_two_projectors(self):
        root = Path(self.tmp.name) / 'D AI' / 'models'
        root.mkdir(parents=True)
        originals = {}
        for index in range(6):
            path = root / f'fixture-{index}-Q4.gguf'
            _write_gguf_header(path, 3)
            originals[path.name] = path.read_bytes()
        for index in range(2):
            path = root / f'mmproj-fixture-{index}-F16.gguf'
            _write_gguf_header(path, 2)
            originals[path.name] = path.read_bytes()
        (root / 'ignored-folder.gguf').mkdir()
        (root / 'notes.md').write_text('not a model', encoding='utf-8')
        (root / 'weights-a.safetensors').write_bytes(b'fixture')
        (root / 'weights-b.safetensors').write_bytes(b'fixture')
        picker_home = Path(self.tmp.name) / 'picker-home-12'
        picker_home.mkdir()
        with (mock.patch.object(pick_model, 'MODELS', root),
              mock.patch.object(pick_model, 'LAST', picker_home / 'last_model.txt'),
              mock.patch.object(pick_model, 'ROOT', picker_home)):
            result = self.adapter.local_models()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['scanned_entries'], 12)
        self.assertEqual(len(result['models']), 6)
        self.assertEqual(len(result['projectors']), 2)
        self.assertEqual(result['ignored_count'], 1)
        self.assertEqual(result['ignored'][0]['name'], 'ignored-folder.gguf')
        self.assertEqual(result['ignored'][0]['reason'], 'not_regular')
        self.assertEqual({path.name: path.read_bytes() for path in root.glob('*.gguf') if path.is_file()}, originals)

    def test_local_model_catalog_reports_corruption_and_access_denial_per_file(self):
        from windows_app.backend import model_lifecycle as lifecycle_module

        root = Path(self.tmp.name) / 'models-with-diagnostics'
        root.mkdir()
        locked = root / 'locked-Q4.gguf'
        _write_gguf_header(locked)
        corrupt = root / 'corrupt-Q4.gguf'
        corrupt.write_bytes(b'not a gguf')
        open_plain = lifecycle_module._open_plain_file

        def deny_locked(path):
            if Path(path).name == locked.name:
                raise PermissionError(13, 'access denied')
            return open_plain(path)

        picker_home = Path(self.tmp.name) / 'picker-home-diagnostics'
        picker_home.mkdir()
        with (mock.patch.object(pick_model, 'MODELS', root),
              mock.patch.object(pick_model, 'LAST', picker_home / 'last_model.txt'),
              mock.patch.object(pick_model, 'ROOT', picker_home),
              mock.patch.object(lifecycle_module, '_open_plain_file', side_effect=deny_locked)):
            result = self.adapter.local_models()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['models'], [])
        self.assertEqual(result['ignored_by_reason'], {'access_denied': 1, 'invalid_header': 1})
        by_name = {item['name']: item for item in result['ignored']}
        self.assertIn('ACL', by_name['locked-Q4.gguf']['diagnostic'])
        self.assertEqual(by_name['locked-Q4.gguf']['system_error']['errno'], 13)
        self.assertIn('заголов', by_name['corrupt-Q4.gguf']['diagnostic'].casefold())

    def test_local_model_planner_uses_allowlisted_filename_and_returns_read_only_estimate(self):
        root = Path(self.tmp.name) / 'models'
        root.mkdir()
        model = root / 'synthetic-Q4.gguf'
        _write_gguf_header(model)
        picker_home = Path(self.tmp.name) / 'picker-home'
        picker_home.mkdir()
        memory_plan = {
            'layers': 2, 'gpu_blocks': 1, 'n': 36, 'gpu_part': 1.25, 'cpu_part': 2.5,
            'ram_need': 4.5, 'ram': 7.0, 'vram': 3.0, 'ram_known': True, 'vram_known': True,
            'kv_total': 0.5, 'kv_vram': 0.2, 'kv_ram': 0.3, 'vram_reserve': 1.0,
            'verdict': 'synthetic planner fixture', 'exact_layers': False, 'mmproj_cpu': False,
        }
        with (mock.patch.object(pick_model, 'MODELS', root),
              mock.patch.object(pick_model, 'LAST', picker_home / 'last_model.txt'),
              mock.patch.object(pick_model, 'ROOT', picker_home),
              mock.patch.object(pick_model, 'model_kv_kb_per_token', return_value=10.0),
              mock.patch.object(pick_model, 'plan', return_value=memory_plan) as planner):
            result = self.adapter.plan_local_model(model.name, 4096)
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['context_tokens'], 4096)
            self.assertEqual(result['plan']['gpu_layers_auto'], 2)
            self.assertEqual(result['plan']['ram_required_with_reserve_gib'], 4.5)
            self.assertFalse(result['plan']['exact_weight_profile'])
            self.assertTrue(result['read_only'])
            self.assertNotIn(str(root), json.dumps(result))
            self.assertEqual(planner.call_args.args, (model, 4096))
            self.assertFalse(self.adapter.plan_local_model('../synthetic-Q4.gguf', 4096)['ok'])
            self.assertFalse(self.adapter.plan_local_model(model.name, True)['ok'])
            self.assertFalse(self.adapter.plan_local_model(model.name, 1000)['ok'])
            self.assertEqual(planner.call_count, 1, 'invalid selections must not reach the planner')

    def test_blender_render_settings_are_session_scoped_and_blocked_when_disabled_or_busy(self):
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        sid = self.adapter.state()['state']['session_id']
        lifecycle = LocalBlenderLifecycle(Path(self.tmp.name) / 'desktop-data', self.manager)
        self.manager.desktop_blender_lifecycle = lifecycle
        history_before = copy.deepcopy(self.manager.session['messages'])
        settings = {'preview':{'width':640}, 'final':{'samples':96}}
        saved = self.adapter.set_blender_render_settings(sid, settings)
        self.assertTrue(saved['ok'], saved)
        self.assertEqual(saved['render_settings']['preview']['width'], 640)
        self.assertEqual(saved['render_settings']['final']['samples'], 96)
        self.assertEqual(self.adapter.blender_status(sid)['blender']['render_settings'], saved['render_settings'])
        self.assertEqual(self.manager.session['messages'], history_before, 'module settings must not change chat history')
        self.assertFalse(self.adapter.set_blender_render_settings('other-chat', settings)['ok'])
        self.assertFalse(self.adapter.set_blender_render_settings(sid, {'preview':{'device':['GPU']}})['ok'])

        self.assertTrue(self.adapter.set_session_disabled_components(sid, ['blender'])['ok'])
        disabled = self.adapter.set_blender_render_settings(sid, settings)
        self.assertFalse(disabled['ok'])
        self.assertEqual(disabled['error']['code'], 'component_disabled')
        self.assertTrue(self.adapter.set_session_disabled_components(sid, [])['ok'])
        self.manager.voice_busy = True
        try:
            busy = self.adapter.set_blender_render_settings(sid, settings)
            self.assertFalse(busy['ok'])
        finally:
            self.manager.voice_busy = False
        self.assertEqual(lifecycle.render_settings(), saved['render_settings'])

    def test_blender_requires_per_action_confirmation_session_scope_and_component_policy(self):
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        sid = self.adapter.state()['state']['session_id']
        data_dir = Path(self.tmp.name) / 'desktop-data'
        self.manager.desktop_blender_lifecycle = LocalBlenderLifecycle(data_dir, self.manager)
        exe = Path(self.tmp.name) / 'blender.exe'
        exe.write_bytes(b'synthetic placeholder; never executed')

        selected = self.adapter.set_blender_executable(sid, str(exe))
        self.assertTrue(selected['ok'], selected)
        self.assertEqual(selected['blender']['executable'], str(exe.resolve()))
        status = self.adapter.blender_status(sid)
        self.assertTrue(status['ok'], status)
        self.assertTrue(status['blender']['component_available'])
        self.assertTrue(status['blender']['executable_exists'])
        self.assertFalse(status['blender']['version_probe_performed'])
        self.assertFalse(self.adapter.blender_status('other-chat')['ok'])
        self.assertFalse(self.adapter.set_blender_executable('other-chat', str(exe))['ok'])

        with mock.patch.object(agent, '_load_blender_component') as load_component:
            unconfirmed = self.adapter.start_blender_action(sid, {'action':'versions'}, False)
            self.assertFalse(unconfirmed['ok'])
            self.assertEqual(unconfirmed['error']['code'], 'confirmation_required')
            load_component.assert_not_called()
        with mock.patch.object(agent, '_component_disabled', return_value=True):
            disabled = self.adapter.start_blender_action(sid, {'action':'versions'}, True)
        self.assertFalse(disabled['ok'])
        self.assertEqual(disabled['error']['code'], 'component_disabled')
        self.assertFalse(self.manager.blender_busy)

        with mock.patch.object(agent, '_blender_component_present', return_value=False):
            unavailable = self.adapter.start_blender_action(sid, {'action':'versions'}, True)
            unavailable_status = self.adapter.blender_status(sid)
        self.assertFalse(unavailable['ok'])
        self.assertEqual(unavailable['error']['code'], 'component_not_installed')
        self.assertFalse(unavailable_status['blender']['component_available'])
        self.assertEqual(unavailable_status['blender']['unavailable_reason'], 'component_not_installed')

    def test_confirmed_blender_action_is_single_job_and_gate_unlocks_on_completion(self):
        import blender_tools
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        sid = self.adapter.state()['state']['session_id']
        lifecycle = LocalBlenderLifecycle(Path(self.tmp.name) / 'desktop-data', self.manager)
        self.manager.desktop_blender_lifecycle = lifecycle
        entered = threading.Event()
        release = threading.Event()

        def execute(_plan, _workspace, _executable, _cancel, _kill_tree, timeout=1800):
            entered.set()
            release.wait(3)
            return 'synthetic versions output'

        with (mock.patch.object(blender_tools, 'execute', side_effect=execute),
              mock.patch.object(agent, '_load_policy', return_value={'deny':[], 'ask':[], 'allow':[]}),
              mock.patch.object(agent, '_analysis_rule_hits', return_value=False)):
            started = self.adapter.start_blender_action(sid, {'action':'versions'}, True)
            self.assertTrue(started['ok'], started)
            self.assertTrue(entered.wait(2))
            self.assertTrue(started['confirmed_once'])
            self.assertEqual(started['job']['session_id'], sid)
            self.assertTrue(self.manager.blender_busy)
            unconfirmed_stop = self.adapter.stop_blender_action(sid, started['job']['job_id'], False)
            self.assertFalse(unconfirmed_stop['ok'])
            self.assertEqual(unconfirmed_stop['error']['code'], 'confirmation_required')
            self.assertFalse(self.adapter.start_blender_action(sid, {'action':'versions'}, True)['ok'])
            with self.assertRaises(RuntimeError):
                self.manager.new_session()
            with self.assertRaises(RuntimeError):
                self.manager.set_generation_limit(128)
            self.assertFalse(self.adapter.stop_local_model()['ok'])
            release.set()
            worker = lifecycle._worker
            worker.join(3)
            self.assertFalse(worker.is_alive())

        final = self.adapter.blender_status(sid)
        self.assertTrue(final['ok'], final)
        self.assertFalse(final['blender']['busy'])
        self.assertEqual(final['blender']['job']['status'], 'completed')
        self.assertEqual(final['blender']['job']['result'], 'synthetic versions output')
        self.assertTrue(self.adapter.create_session()['ok'])

    def test_web_manager_close_cancels_and_joins_owned_blender_task(self):
        import time
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        lifecycle = LocalBlenderLifecycle(Path(self.tmp.name) / 'desktop-data', self.manager)
        self.manager.desktop_blender_lifecycle = lifecycle
        entered = threading.Event()
        observed_cancel = threading.Event()

        def execute(_plan, _workspace, _exe, cancel, _kill_tree, timeout=1800):
            entered.set()
            deadline = time.monotonic() + 3
            while not cancel() and time.monotonic() < deadline:
                time.sleep(0.005)
            if cancel(): observed_cancel.set()
            return 'stopped'

        lifecycle.start(str(self.manager.session['id']), Path(self.manager.session['cwd']),
                        {'action':'render'}, None, execute, lambda _proc: None)
        self.assertTrue(entered.wait(2))
        worker = lifecycle._worker
        self.manager.close()
        self.assertTrue(observed_cancel.is_set())
        self.assertFalse(worker.is_alive())
        self.assertFalse(self.manager.blender_busy)

    def test_b1_http_prompt_profile_setting_is_persisted_and_reported(self):
        import http.client
        self.manager.prompt_profile_file = Path(self.tmp.name) / 'prompt-profile.json'
        self.manager.prompt_profile_override = 'auto'
        self.manager._local_base_url = 'http://127.0.0.1:5001/v1'
        self.manager._local_model = 'Qwen3-8B.gguf'
        server = web_app.LocalHTTPServer(('127.0.0.1', 0), web_app.RequestHandler)
        server.manager = self.manager
        server.csrf_token = 'synthetic-csrf'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'}):
                def post(body):
                    connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                    connection.request('POST', '/api/b1', body=json.dumps(body), headers={
                        'Content-Type':'application/json', 'X-CSRF-Token':'synthetic-csrf'})
                    response = connection.getresponse()
                    code, result = response.status, json.loads(response.read())
                    connection.close()
                    return code, result
                save_code, saved = post({'action':'set_prompt_profile', 'profile':'small'})
                state_code, state = post({'action':'state'})
                invalid_code, invalid = post({'action':'set_prompt_profile', 'profile':'not-a-profile'})
            self.assertEqual(save_code, 200)
            self.assertTrue(saved['ok'], saved)
            self.assertEqual(saved['prompt_profile']['configured'], 'small')
            self.assertEqual(saved['prompt_profile']['active'], 'small')
            self.assertEqual(state_code, 200)
            self.assertEqual(state['state']['prompt_profile']['configured'], 'small')
            self.assertEqual(invalid_code, 400)
            self.assertIn('Допустимы только профили', invalid['error'])
            self.assertEqual(json.loads(self.manager.prompt_profile_file.read_text()), {'profile':'small'})
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_b1_http_blender_status_and_settings_dispatch_rejects_manual_actions(self):
        import http.client
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        sid = self.adapter.state()['state']['session_id']
        self.manager.desktop_blender_lifecycle = LocalBlenderLifecycle(Path(self.tmp.name) / 'desktop-data', self.manager)
        server = web_app.LocalHTTPServer(('127.0.0.1', 0), web_app.RequestHandler)
        server.manager = self.manager
        server.csrf_token = 'synthetic-csrf'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.manager.base_url = 'http://127.0.0.1:5001/v1'
            with mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'}):
                def post(body):
                    connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                    connection.request('POST', '/api/b1', body=json.dumps(body), headers={
                        'Content-Type':'application/json', 'X-CSRF-Token':'synthetic-csrf'})
                    response = connection.getresponse()
                    code, result = response.status, json.loads(response.read())
                    connection.close()
                    return code, result
                status_code, status = post({'action':'blender_status', 'session_id':sid})
                settings_code, settings = post({'action':'set_blender_render_settings', 'session_id':sid,
                                                 'settings':{'preview':{'width':640}, 'final':{'samples':96}}})
                start_code, rejected_start = post({'action':'blender_start', 'session_id':sid,
                                                   'args':{'action':'versions'}, 'confirmed':True})
                stop_code, rejected_stop = post({'action':'blender_stop', 'session_id':sid,
                                                 'job_id':'synthetic-stale-job', 'confirmed':True})
            self.assertEqual(status_code, 200)
            self.assertTrue(status['ok'], status)
            self.assertIn('blender', status)
            self.assertEqual(settings_code, 200)
            self.assertTrue(settings['ok'], settings)
            self.assertEqual(settings['render_settings']['preview']['width'], 640)
            self.assertEqual(settings['render_settings']['final']['samples'], 96)
            self.assertEqual(start_code, 400)
            self.assertEqual(stop_code, 400)
            self.assertIn('Неизвестное действие B1', rejected_start['error'])
            self.assertIn('Неизвестное действие B1', rejected_stop['error'])
            self.assertFalse(self.manager.blender_busy)
            self.assertTrue(self.manager.desktop_blender_lifecycle.settings_file.is_file())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_b1_http_local_models_action_dispatches_through_local_adapter(self):
        import http.client
        root = Path(self.tmp.name) / 'models'
        root.mkdir()
        model = root / 'synthetic-Q4.gguf'
        _write_gguf_header(model)
        picker_home = Path(self.tmp.name) / 'picker-home'
        picker_home.mkdir()
        server = web_app.LocalHTTPServer(('127.0.0.1', 0), web_app.RequestHandler)
        server.manager = self.manager
        server.csrf_token = 'synthetic-csrf'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.manager.base_url = 'http://127.0.0.1:5001/v1'
            with (mock.patch.object(pick_model, 'MODELS', root),
                  mock.patch.object(pick_model, 'LAST', picker_home / 'last_model.txt'),
                  mock.patch.object(pick_model, 'ROOT', picker_home),
                  mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'})):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                connection.request('POST', '/api/b1', body=json.dumps({'action':'local_models'}),
                                  headers={'Content-Type':'application/json', 'X-CSRF-Token':'synthetic-csrf'})
                result = json.loads(connection.getresponse().read())
                connection.close()
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['models'][0]['name'], model.name)
            self.assertEqual(result['models_directory'], str(root))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_b1_http_rejects_removed_translate_action(self):
        import http.client
        self.manager.base_url = 'http://127.0.0.1:5001/v1'
        server = web_app.LocalHTTPServer(('127.0.0.1', 0), web_app.RequestHandler)
        server.manager = self.manager
        server.csrf_token = 'synthetic-csrf'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'}):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                body = json.dumps({'action':'translate', 'text':'hello', 'context':'greeting'}).encode()
                connection.request('POST', '/api/b1', body=body,
                                  headers={'Content-Type':'application/json', 'X-CSRF-Token':'synthetic-csrf',
                                           'Origin':f'http://127.0.0.1:{server.server_port}'})
                response = connection.getresponse()
                desktop_result = json.loads(response.read())
                connection.close()
            self.assertEqual(response.status, 400)
            self.assertIn('Неизвестное действие B1', desktop_result['error'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_b1_watch_and_snapshots_include_voice_and_blender_busy_flags(self):
        self.manager.voice_busy = True
        self.manager.blender_busy = True
        try:
            watch = self.adapter.watch()
            snapshot = self.adapter.snapshot()
            state = self.adapter.state()['state']
            self.assertTrue(watch['voice_busy'])
            self.assertTrue(watch['blender_busy'])
            for payload in (snapshot['state'], state):
                self.assertTrue(payload['voice_busy'])
                self.assertTrue(payload['blender_busy'])
                self.assertNotIn('translation_busy', payload)
        finally:
            self.manager.voice_busy = False
            self.manager.blender_busy = False

    def test_vision_restriction_blocks_attached_image_before_provider_contact(self):
        import base64
        session = self.adapter.state()['state']['session_id']
        self.assertTrue(self.adapter.set_session_disabled_components(session, ['vision'])['ok'])
        before = list(self.manager.session['messages'])
        png = base64.b64encode(b'\x89PNG\r\n\x1a\nsynthetic').decode('ascii')
        with mock.patch.object(self.manager, 'model_readiness') as readiness:
            with self.assertRaisesRegex(ValueError, 'Vision отключён'):
                self.manager.send('test', image={'type':'image/png','data':png}, expected_session_id=session)
            readiness.assert_not_called()
        self.assertEqual(before, self.manager.session['messages'])
        self.assertFalse(self.manager.busy)

    def test_compaction_latch_survives_switching_between_chats_in_process(self):
        first = self.adapter.state()['state']['session_id']
        self.manager.session['messages'].append({'role':'user','content':'synthetic'})
        self.assertTrue(agent.save_session(self.manager.session))
        with agent.turn_runtime_scope(self.manager.session):
            agent._compact_runtime()['compact_blocked'] = True
        second = self.adapter.create_session()['state']['session_id']
        self.assertNotEqual(first, second)
        with agent.turn_runtime_scope(self.manager.session):
            self.assertFalse(agent._compact_runtime().get('compact_blocked'))
        self.assertTrue(self.adapter.select_session(first)['ok'])
        with agent.turn_runtime_scope(self.manager.session):
            self.assertTrue(agent._compact_runtime().get('compact_blocked'))
        self.assertNotIn('_b1_runtime', agent.load_session(first))

    def test_core_rejects_parallel_turn_and_releases_guard_after_exception(self):
        entered, release = threading.Event(), threading.Event()
        def first(*_args, **_kwargs):
            entered.set()
            release.wait(5)
            raise ValueError('synthetic')
        errors = []
        def worker():
            try:
                agent.chat_turn('fake', 'fake', [], False)
            except ValueError:
                errors.append('first failed')
        with mock.patch.object(agent, '_chat_turn_impl', side_effect=first):
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(RuntimeError):
                    agent.chat_turn('fake', 'fake', [], False)
            finally:
                release.set()
                thread.join(5)
        self.assertEqual(errors, ['first failed'])
        with mock.patch.object(agent, '_chat_turn_impl', return_value='ok'):
            self.assertEqual(agent.chat_turn('fake', 'fake', [], False), 'ok')

    def test_late_helper_event_cannot_enter_new_request(self):
        import contextvars
        session = self.adapter.state()['state']['session_id']
        release_old = threading.Event()
        old_sent = threading.Event()
        second_entered = threading.Event()
        second_release = threading.Event()
        threads = []
        old_permission = []
        def first_model(*_args, **_kwargs):
            ctx = contextvars.copy_context()
            def late():
                release_old.wait(5)
                agent._ui_event('assistant_delta', text='OLD_REQUEST_SECRET')
                old_permission.append(self.manager.ask_permission('stale', {'klass':'exec','parts':[]}, 'stale'))
                old_sent.set()
            thread = threading.Thread(target=ctx.run, args=(late,))
            threads.append(thread)
            thread.start()
            return 'first'
        def second_model(*_args, **_kwargs):
            second_entered.set()
            second_release.wait(5)
            return 'second'
        try:
            with mock.patch.object(agent, 'call_model', side_effect=first_model):
                first = self.adapter.send(session, 'first')
                self.assertTrue(first['ok'])
                self.wait_turn()
            with mock.patch.object(agent, 'call_model', side_effect=second_model):
                second = self.adapter.send(session, 'second')
                self.assertTrue(second['ok'])
                self.assertTrue(second_entered.wait(3))
                agent._ui_event('assistant_delta', text='UNSCOPED_SECRET')
                release_old.set()
                self.assertTrue(old_sent.wait(3))
                self.assertEqual(old_permission, ['cancelled'])
                self.assertEqual(self.manager.ask_permission('unscoped', {'klass':'exec','parts':[]}, 'unscoped'), 'cancelled')
                self.assertFalse(self.manager.pending_permissions)
                self.assertNotIn('SECRET', str(self.manager.b1_snapshot()))
                self.assertNotIn('SECRET', str(self.adapter.events(session, second['request_id'])))
                second_release.set()
                self.wait_turn()
        finally:
            release_old.set()
            second_release.set()
            for thread in threads:
                thread.join(5)

    def test_stale_stop_does_not_cancel_new_request_and_active_turn_survives_chat_switch(self):
        session = self.adapter.state()['state']['session_id']
        with mock.patch.object(agent, 'call_model', return_value='первый ответ'):
            first = self.adapter.send(session, 'первый запрос')
            self.wait_turn()
        entered, release = threading.Event(), threading.Event()
        def waiting(*args, **kwargs):
            entered.set()
            release.wait(5)
            return 'второй ответ'
        with mock.patch.object(agent, 'call_model', side_effect=waiting):
            second = self.adapter.send(session, 'второй запрос')
            self.assertTrue(entered.wait(3))
            self.assertFalse(self.adapter.stop(first['request_id'])['ok'])
            self.assertFalse(agent.WEB_CANCEL_EVENT.is_set())
            created = self.adapter.create_session()
            self.assertTrue(created['ok'], created)
            background_chat = created['state']['session_id']
            self.assertNotEqual(background_chat, session)
            self.assertEqual(self.manager.active_session['id'], session)
            self.assertEqual(self.manager.session['id'], background_chat)
            self.assertTrue(self.adapter.select_session(session)['ok'])
            self.assertIs(self.manager.session, self.manager.active_session)
            selected_background = self.adapter.select_session(background_chat)
            self.assertTrue(selected_background['ok'], selected_background)
            checkpoint = self.adapter.snapshot()
            self.assertEqual(checkpoint['state']['session_id'], background_chat)
            self.assertEqual(checkpoint['active']['session_id'], session)
            with self.assertRaises(RuntimeError):
                self.manager.set_generation_limit(128)
            self.assertTrue(self.adapter.stop(second['request_id'])['ok'])
            release.set()
            self.wait_turn()
        events = self.adapter.events(session, second['request_id'])['events']
        terminals = [e for e in events if e['type'] == 'turn_done']
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]['status'], 'cancelled')
        self.assertEqual(self.manager.session['id'], background_chat)
        self.assertIn('второй запрос', agent.load_session(session)['messages'][-2]['content'])
        self.assertTrue(agent.load_session(session)['messages'][-1]['content'].startswith('второй ответ'))
        self.assertIsNone(self.manager.active_session)
        self.assertFalse(self.adapter.stop(second['request_id'])['ok'])

    def test_successful_turn_finishes_in_source_history_after_new_chat_is_selected(self):
        source_session = self.adapter.state()['state']['session_id']
        entered, release = threading.Event(), threading.Event()

        def slow_success(*_args, **_kwargs):
            agent._ui_event('reasoning_delta', text='source turn provider reasoning')
            agent._ui_event('tool_start', id='source-tool', name='read_file', args={'path':'source.txt'})
            agent._ui_event('tool_end', id='source-tool', name='read_file', result='source activity fixture',
                            elapsed=0.01, status='done')
            entered.set()
            release.wait(5)
            return 'ответ завершён после переключения'

        with mock.patch.object(agent, 'call_model', side_effect=slow_success):
            sent = self.adapter.send(source_session, 'долгий запрос в исходном чате')
            self.assertTrue(entered.wait(3))
            created = self.adapter.create_session()
            self.assertTrue(created['ok'], created)
            other_session = created['state']['session_id']
            self.assertNotEqual(other_session, source_session)
            self.assertEqual(self.adapter.snapshot()['active']['session_id'], source_session)
            release.set()
            self.wait_turn()

        source = agent.load_session(source_session)
        other = agent.load_session(other_session)
        self.assertEqual(self.manager.session['id'], other_session)
        self.assertIn('долгий запрос в исходном чате', source['messages'][-2]['content'])
        self.assertEqual(source['messages'][-1]['content'], 'ответ завершён после переключения')
        self.assertNotIn('ответ завершён после переключения', json.dumps(other, ensure_ascii=False))
        source_details = source['ui_details'][-1]
        self.assertEqual(source_details['tools'][0]['id'], 'source-tool')
        self.assertIn({'kind':'tool', 'tool_id':'source-tool'}, source_details['activity'])
        self.assertNotIn('source activity fixture', json.dumps(other, ensure_ascii=False))
        terminal = [event for event in self.adapter.events(source_session, sent['request_id'])['events']
                    if event['type'] == 'turn_done']
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0]['status'], 'completed')
        snapshot = self.adapter.snapshot()
        self.assertEqual(snapshot['state']['session_id'], other_session)
        self.assertIsNone(snapshot['active'])
        self.assertEqual(snapshot['terminal']['session_id'], source_session)
        self.assertEqual(snapshot['terminal']['request_id'], sent['request_id'])
        self.assertNotIn('reasoning', snapshot['terminal'],
                         'a different selected chat must not receive terminal reasoning text')
        source_events = self.adapter.events(source_session, sent['request_id'])['events']
        self.assertEqual(''.join(event['text'] for event in source_events
                                 if event['type'] in {'reasoning_delta', 'reasoning_full'}),
                         'source turn provider reasoning')
        self.assertTrue(self.adapter.select_session(source_session)['ok'])
        self.assertEqual(self.adapter.snapshot()['terminal']['reasoning'], 'source turn provider reasoning')

    def test_repeated_blender_errors_publish_terminal_and_clear_busy_state(self):
        session = self.adapter.state()['state']['session_id']
        tool_replies = [
            '<tool>' + json.dumps({
                'name':'blender', 'args':{'action':'python', 'code':f'print({index})'},
            }) + '</tool>'
            for index in range(agent.MAX_CONSECUTIVE_TOOL_ERRORS)
        ]
        replies = iter(tool_replies)
        executions = []

        def fake_model(*_args, **_kwargs):
            return next(replies)

        def failed_blender_tool(call, *_args, **_kwargs):
            index = len(executions)
            tool_id = f'synthetic-blender-{index}'
            executions.append(call)
            result = 'Ошибка Blender: synthetic failure'
            agent._ui_event('tool_start', id=tool_id, name=call['name'], args=call['args'])
            agent._ui_event('tool_end', id=tool_id, name=call['name'], result=result,
                            elapsed=0.01, status='error')
            return result

        with mock.patch.object(agent, 'call_model', side_effect=fake_model), \
             mock.patch.object(agent, 'run_tool', side_effect=failed_blender_tool):
            request = self.adapter.send(session, 'Create a Blender scene.')
            self.assertTrue(request['ok'], request)
            self.wait_turn()

        events = self.adapter.events(session, request['request_id'])['events']
        failures = [event for event in events if event['type'] == 'tool_end']
        model_errors = [event for event in events if event['type'] == 'model_error']
        terminals = [event for event in events if event['type'] == 'turn_done']
        self.assertEqual(len(executions), agent.MAX_CONSECUTIVE_TOOL_ERRORS)
        self.assertEqual(len(failures), agent.MAX_CONSECUTIVE_TOOL_ERRORS)
        self.assertTrue(all(event['status'] == 'error' for event in failures))
        self.assertEqual(len(model_errors), 1)
        self.assertIn('ошибка выполнения запроса', model_errors[0]['error'].lower())
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]['status'], 'failed')
        snapshot = self.adapter.snapshot()
        self.assertFalse(snapshot['state']['busy'])
        self.assertIsNone(snapshot['active'])
        self.assertEqual(snapshot['terminal']['status'], 'failed')
        self.assertIn('последовательных ошибок', str(self.adapter.history(session)).lower())

    def test_exception_ends_request_once_and_does_not_expose_internal_error_in_contract(self):
        session = self.adapter.state()['state']['session_id']
        with mock.patch.object(agent, 'chat_turn', side_effect=RuntimeError('dummy-private-value')):
            result = self.adapter.send(session, 'проверка')
            self.wait_turn()
        terminal = [e for e in self.adapter.events(session, result['request_id'])['events'] if e['type'] == 'turn_done']
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0]['status'], 'failed')
        self.assertNotIn('dummy-private-value', str(self.adapter.events(session, result['request_id'])))
        self.assertNotIn('dummy-private-value', str(self.adapter.history(session)))
        self.assertFalse(self.manager.busy)

    def test_finalization_exception_releases_slot_and_produces_terminal(self):
        session = self.adapter.state()['state']['session_id']
        with mock.patch.object(agent, 'chat_turn', return_value=None), \
             mock.patch.object(self.manager, '_commit_turn_details', side_effect=RuntimeError('synthetic')):
            result = self.adapter.send(session, 'test')
            self.wait_turn()
        events = self.adapter.events(session, result['request_id'])['events']
        terminals = [e for e in events if e['type'] == 'turn_done']
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]['status'], 'failed')
        self.assertFalse(self.manager.busy)
        self.assertIsNone(self.manager.active_request)

    def test_events_cursor_overflow_and_invalid_cursor_are_explicit(self):
        self.manager.hub = web_app.EventHub(max_events=2)
        for i in range(3):
            self.manager.hub.publish({'type':'synthetic', 'session_id':'s', 'request_id':'r', 'i':i})
        self.assertEqual(self.adapter.events('s', 'r', 0)['error']['code'], 'events_expired')
        self.assertEqual(self.adapter.events('s', 'r', -1)['error']['code'], 'invalid_request')
        self.assertEqual(len(self.adapter.events('s', 'r', 1)['events']), 2)

    def test_new_turn_clears_previous_terminal_reasoning_from_recovery(self):
        session_id = self.adapter.state()['state']['session_id']
        self.manager.last_b1_terminal = {'session_id':session_id, 'request_id':'previous-request',
                                         'reasoning':'previous provider reasoning',
                                         'reasoning_available':True}
        entered, release = threading.Event(), threading.Event()
        def waiting_turn(*_args, **_kwargs):
            entered.set()
            release.wait(5)
            return 'synthetic current answer'
        try:
            with mock.patch.object(agent, 'chat_turn', side_effect=waiting_turn):
                result = self.adapter.send(session_id, 'start a fresh turn')
                self.assertTrue(entered.wait(3))
                snapshot = self.adapter.snapshot()
                self.assertIsNone(snapshot['terminal'], 'a prior turn is not returned beside a new active turn')
                self.assertEqual(snapshot['active']['reasoning'], '')
                self.assertNotIn('previous provider reasoning', json.dumps(snapshot))
                self.adapter.stop(result['request_id'])
                release.set()
                self.wait_turn()
        finally:
            release.set()

    def test_provider_reasoning_text_is_scoped_to_the_active_turn(self):
        session_id = self.adapter.state()['state']['session_id']
        self.manager.busy = True
        self.manager.active_request = (session_id, 'request-with-reasoning')
        self.manager.active_session = self.manager.session
        self.manager.turn_start_index = len(self.manager.session.get('messages', []))
        self.manager.turn_details = {'reasoning':'legacy internal record',
                                     'reasoning_text':'actual provider reasoning for this turn',
                                     'usage':{'reasoning_tokens':12}, 'tools':[], 'metrics':{}, 'live_answer':''}
        first = self.adapter.snapshot()['active']
        self.assertTrue(first['reasoning_available'])
        self.assertEqual(first['reasoning'], 'actual provider reasoning for this turn')
        self.assertNotIn('legacy internal record', json.dumps(first))

        self.manager.active_request = (session_id, 'next-request-without-reasoning')
        self.manager.turn_details = {'reasoning':'legacy internal record', 'reasoning_text':'',
                                     'usage':{'reasoning_tokens':12}, 'tools':[], 'metrics':{}, 'live_answer':''}
        second = self.adapter.snapshot()['active']
        self.assertFalse(second['reasoning_available'], 'token counts without provider text are not reasoning text')
        self.assertEqual(second['reasoning'], '')
        self.assertNotIn('actual provider reasoning for this turn', json.dumps(second),
                         'a new turn must not inherit prior reasoning text')
        self.manager.busy = False
        self.manager.active_request = None
        self.manager.active_session = None
        self.manager.turn_details = None

    def test_local_fake_provider_through_real_loop_and_event_adapter(self):
        calls = []
        class Provider(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"data":[{"id":"fake"}]}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                chunks = [
                    {'choices':[{'delta': {'reasoning_content':'synthetic thought'}, 'finish_reason':None}]},
                    {'choices':[{'delta': {'content':'synthetic streamed answer'}, 'finish_reason':None}]},
                    {'choices':[{'delta': {}, 'finish_reason':'stop'}]},
                ]
                encoded = [('data: ' + json.dumps(chunk) + '\n\n').encode() for chunk in chunks]
                body = b''.join(encoded) + b'data: [DONE]\n\n'
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(encoded[0]); self.wfile.flush()
                self.server.reasoning_sent.set()
                self.server.reasoning_release.wait(5)
                self.wfile.write(b''.join(encoded[1:]) + b'data: [DONE]\n\n'); self.wfile.flush()
            def log_message(self, *_args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        server.reasoning_sent = threading.Event()
        server.reasoning_release = threading.Event()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.manager.base_url = f'http://127.0.0.1:{server.server_address[1]}/v1'
            self.manager.model_readiness = web_app.WebManager.model_readiness.__get__(self.manager)
            session = self.adapter.state()['state']['session_id']
            result = self.adapter.send(session, 'synthetic hello')
            self.assertTrue(result['ok'], result)
            self.assertTrue(server.reasoning_sent.wait(3), 'provider did not send the private reasoning fixture')
            for _ in range(100):
                with self.manager.hub.condition:
                    raw_reasoning = any(event.get('type') == 'reasoning_delta' and event.get('request_id') == result['request_id']
                                        for _seq, event in self.manager.hub.events)
                if raw_reasoning:
                    break
                time.sleep(.01)
            self.assertTrue(raw_reasoning, 'the core should receive the fixture before B1 redaction')
            active_snapshot = self.adapter.snapshot()['active']
            self.assertIsNotNone(active_snapshot)
            self.assertTrue(active_snapshot['reasoning_available'])
            self.assertEqual(active_snapshot['reasoning'], 'synthetic thought')
            interim_events = self.adapter.events(session, result['request_id'], result['event_cursor'])['events']
            interim_reasoning = [event for event in interim_events if event['type'] in {'reasoning_delta', 'reasoning_full'}]
            self.assertEqual(''.join(event['text'] for event in interim_reasoning), 'synthetic thought')
            self.assertTrue(all(event['session_id'] == session and event['request_id'] == result['request_id']
                                for event in interim_reasoning))
            server.reasoning_release.set()
            self.wait_turn()
            events = self.adapter.events(session, result['request_id'])['events']
            self.assertTrue(any(e['type'] == 'assistant_delta' and 'synthetic' in e['text'] for e in events))
            reasoning_events = [event for event in events if event['type'] in {'reasoning_delta', 'reasoning_full'}]
            self.assertEqual(''.join(event['text'] for event in reasoning_events), 'synthetic thought')
            self.assertEqual(sum(e['type'] == 'turn_done' for e in events), 1)
            self.assertEqual(next(e for e in events if e['type'] == 'turn_done')['reasoning'], 'synthetic thought')
            self.assertTrue(any(e['type'] == 'generation_finished' and e['finish_reason'] == 'stop' for e in events))
            self.assertEqual(next(e for e in events if e['type'] == 'turn_done')['finish_reason'], 'stop')
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]['stream'], True)
            history = self.adapter.history(session)['messages']
            self.assertIn('synthetic streamed answer', str(history))
            self.assertNotIn('synthetic thought', str(history))
            self.assertNotIn('reasoning', json.dumps(history))
        finally:
            server.reasoning_release.set()
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_nonstream_provider_reasoning_is_delivered_once_as_real_text(self):
        calls = []
        class Provider(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"data":[{"id":"fake"}]}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                body = json.dumps({'choices':[{'message':{
                    'content':'synthetic plain answer',
                    'reasoning_content':'actual nonstream provider reasoning',
                },'finish_reason':'stop'}], 'usage':{'reasoning_tokens':9}}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.manager.base_url = f'http://127.0.0.1:{server.server_address[1]}/v1'
            self.manager.model_readiness = web_app.WebManager.model_readiness.__get__(self.manager)
            session = self.adapter.state()['state']['session_id']
            with mock.patch.object(agent, 'STREAM', False):
                result = self.adapter.send(session, 'plain provider fixture')
                self.assertTrue(result['ok'], result)
                self.wait_turn()
            events = self.adapter.events(session, result['request_id'])['events']
            reasoning_events = [event for event in events if event['type'] in {'reasoning_delta', 'reasoning_full'}]
            self.assertEqual(len(reasoning_events), 1)
            self.assertEqual(reasoning_events[0]['type'], 'reasoning_full')
            self.assertEqual(reasoning_events[0]['text'], 'actual nonstream provider reasoning')
            terminal = next(event for event in events if event['type'] == 'turn_done')
            self.assertEqual(terminal['reasoning'], 'actual nonstream provider reasoning')
            self.assertEqual(self.adapter.snapshot()['terminal']['reasoning'], 'actual nonstream provider reasoning')
            self.assertEqual(calls[0]['stream'], False)
            history = self.adapter.history(session)['messages']
            self.assertIn('synthetic plain answer', str(history))
            self.assertNotIn('actual nonstream provider reasoning', str(history))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)

    def test_snapshot_recovers_overflow_and_pending_permission_without_reexecution(self):
        self.manager.hub = web_app.EventHub(max_events=3)
        session = self.adapter.state()['state']['session_id']
        entered = threading.Event()
        calls = []
        def turn(*args, **kwargs):
            calls.append('executed')
            for i in range(8):
                agent._ui_event('assistant_delta', text=str(i))
            entered.set()
            self.manager.ask_permission('synthetic command', {'klass':'exec','parts':[]}, 'test')
        with mock.patch.object(agent, 'chat_turn', side_effect=turn):
            result = self.adapter.send(session, 'overflow')
            self.assertTrue(entered.wait(3))
            for _ in range(100):
                snap = self.adapter.snapshot()
                if snap['active'] and snap['active']['permission']:
                    break
                time.sleep(.01)
            self.assertEqual(self.adapter.events(session, result['request_id'], result['event_cursor'])['error']['code'], 'events_expired')
            self.assertEqual(snap['active']['answer'], '01234567')
            self.assertEqual(snap['active']['request_id'], result['request_id'])
            self.assertEqual(sum(m.get('content') == 'overflow' for m in snap['state']['messages']), 1)
            permit = snap['active']['permission']['id']
            self.assertTrue(self.adapter.resolve_permission(result['request_id'], permit, 'n')['ok'])
            self.wait_turn()
            final = self.adapter.snapshot()
            self.assertIsNone(final['active'])
            self.assertEqual(final['terminal']['request_id'], result['request_id'])
            self.assertEqual(calls, ['executed'])

    def test_compacted_history_requests_full_recovery(self):
        session = self.adapter.state()['state']['session_id']
        self.manager.session['messages'].extend([{'role':'user','content':'old'}, {'role':'assistant','content':'old response'}])
        def compact_turn(_base, _model, messages, *_args, **_kwargs):
            del messages[1:3]
            messages.append({'role':'assistant','content':'new answer'})
        with mock.patch.object(agent, 'chat_turn', side_effect=compact_turn):
            request = self.adapter.send(session, 'new request')
            self.wait_turn()
            events = self.adapter.events(session, request['request_id'], request['event_cursor'])['events']
            terminal = next(event for event in events if event['type'] == 'turn_done')
            self.assertTrue(terminal['history_recovery'])

    def test_rewritten_history_with_same_length_requests_full_recovery(self):
        session = self.adapter.state()['state']['session_id']
        self.manager.session['messages'].extend([{'role':'user','content':'old long text'}, {'role':'assistant','content':'old answer'}])
        def rewrite(_base, _model, messages, *_args, **_kwargs):
            messages[1]['content'] = 'rewritten old'
            messages.append({'role':'assistant','content':'new answer'})
        with mock.patch.object(agent, 'chat_turn', side_effect=rewrite):
            request = self.adapter.send(session, 'new request')
            self.wait_turn()
            events = self.adapter.events(session, request['request_id'], request['event_cursor'])['events']
            self.assertTrue(next(event for event in events if event['type'] == 'turn_done')['history_recovery'])

    def test_wrong_request_cannot_answer_permission(self):
        session = self.adapter.state()['state']['session_id']
        entered = threading.Event()
        def fake_turn(*args, **kwargs):
            entered.set()
            result = self.manager.ask_permission('synthetic command', {'klass':'exec','parts':[]}, 'test')
            self.assertEqual(result, 'n')
        with mock.patch.object(agent, 'chat_turn', side_effect=fake_turn):
            request = self.adapter.send(session, 'разрешение')
            self.assertTrue(entered.wait(3))
            for _ in range(100):
                events = self.adapter.events(session, request['request_id'])['events']
                permissions = [e for e in events if e['type'] == 'permission_request']
                if permissions: break
                time.sleep(.01)
            self.assertTrue(permissions)
            permission = permissions[0]['id']
            self.assertFalse(self.adapter.resolve_permission('wrong', permission, 'y')['ok'])
            self.assertTrue(self.adapter.resolve_permission(request['request_id'], permission, 'n')['ok'])
            self.wait_turn()
        self.assertFalse(self.adapter.resolve_permission(request['request_id'], permission, 'y')['ok'])

    def test_context_api_is_session_scoped_and_reports_existing_core_rules(self):
        session_id = self.adapter.state()['state']['session_id']
        self.manager.session['messages'].extend([
            {'role': 'user', 'content': 'A compact test message.'},
            {'role': 'assistant', 'content': 'A short response.'},
        ])
        result = self.adapter.context(session_id)
        self.assertTrue(result['ok'], result)
        context = result['context']
        self.assertEqual(context['session_id'], session_id)
        self.assertGreaterEqual(context['used_tokens'], 0)
        self.assertEqual(context['limit_tokens'], agent.CONTEXT_HINT)
        self.assertEqual(context['compact_trigger_percent'], round(agent.COMPACT_TRIGGER * 100, 1))
        self.assertEqual(context['method'], 'existing_core_character_estimate_with_usage_calibration')
        self.assertTrue(context['read_only'])
        self.assertFalse(self.adapter.context('another-session')['ok'])

    def test_manual_compaction_calls_existing_core_path_and_persists(self):
        session_id = self.adapter.state()['state']['session_id']
        messages = self.manager.session['messages']
        messages.extend([{'role': 'user', 'content': 'old prompt'},
                         {'role': 'assistant', 'content': 'old answer'}])

        def compact(existing, base_url, model, *, force, manual):
            self.assertIs(existing, messages)
            self.assertEqual((base_url, model), (self.manager.base_url, self.manager.model))
            self.assertTrue(force)
            self.assertTrue(manual)
            existing[:] = [existing[0], {'role': 'user', 'content': '[КОНСПЕКТ test]'}]
            return '[контекст сокращён]'

        with mock.patch.object(agent, '_auto_compact', side_effect=compact) as core_compact:
            result = self.adapter.compact(session_id)
        self.assertTrue(result['ok'], result)
        self.assertTrue(result['changed'])
        self.assertEqual(result['compaction'], 'existing_core_manual_auto_compact')
        core_compact.assert_called_once()
        self.assertEqual(agent.load_session(session_id)['messages'][-1]['content'], '[КОНСПЕКТ test]')
        self.assertFalse(self.adapter.compact('other-session')['ok'])

    def test_compaction_uncertainty_is_not_retried_or_hidden_as_success(self):
        session_id = self.adapter.state()['state']['session_id']
        self.manager.session['messages'].extend([{'role': 'user', 'content': 'a sufficiently long user request'},
                                                 {'role': 'assistant', 'content': 'a sufficiently long response'}])
        before = json.dumps(self.manager.session['messages'], ensure_ascii=False)
        with mock.patch.object(agent, '_auto_compact', side_effect=agent.ModelError('provider-sensitive text')) as core_compact:
            result = self.adapter.compact(session_id)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'], 'compaction_uncertain')
        self.assertNotIn('provider-sensitive text', result['error']['message'])
        core_compact.assert_called_once()
        self.assertEqual(json.dumps(self.manager.session['messages'], ensure_ascii=False), before)

    def test_network_search_diagnostics_are_query_free_and_passive(self):
        session_id = self.adapter.state()['state']['session_id']
        secret_query = 'MYSTERY-SESSION-ALPHA 946372'
        private_url = 'https://private.example/sentinel-path'
        result_item = {'title': 'MYSTERY SESSION ALPHA 946372 guide', 'url': private_url,
                       'snippet': 'A synthetic result with private fixture wording.'}
        fake_engine = mock.Mock(return_value=[result_item])
        with (mock.patch.object(agent, 'load_order', return_value=['bing']),
              mock.patch.dict(agent.ENGINE_MAP, {'bing': fake_engine}),
              mock.patch.object(agent, 'srch_generic', return_value=[])):
            found, _engine = agent.search_web(secret_query)
        self.assertEqual(found, [result_item])
        diagnostics = self.adapter.search_diagnostics(session_id)
        self.assertTrue(diagnostics['ok'], diagnostics)
        self.assertFalse(diagnostics['probes_network'])
        self.assertEqual(diagnostics['search']['status'], 'results')
        self.assertEqual(diagnostics['search']['result_count'], 1)
        self.assertIsInstance(diagnostics['search']['elapsed_ms'], int)
        self.assertGreaterEqual(diagnostics['search']['elapsed_ms'], 0)
        self.assertEqual(diagnostics['search']['engines'][0]['id'], 'bing')
        serialized = json.dumps(diagnostics, ensure_ascii=False)
        self.assertNotIn(secret_query, serialized)
        self.assertNotIn(private_url, serialized)
        self.assertNotIn('synthetic result with private fixture wording', serialized)
        self.assertNotIn('"error_details":', serialized)
        self.assertNotIn('"error":', serialized)
        self.assertEqual(diagnostics['privacy'], 'query_urls_snippets_and_error_details_not_returned')

    def test_b1_http_context_compact_and_search_diagnostics_dispatch(self):
        import http.client
        session_id = self.adapter.state()['state']['session_id']
        self.manager.base_url = 'http://127.0.0.1:5001/v1'
        server = web_app.LocalHTTPServer(('127.0.0.1', 0), web_app.RequestHandler)
        server.manager = self.manager
        server.csrf_token = 'synthetic-csrf'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'}):
                responses = []
                for action in ('context', 'compact', 'search_diagnostics'):
                    connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                    body = json.dumps({'action': action, 'session_id': session_id}).encode()
                    connection.request('POST', '/api/b1', body=body,
                                       headers={'Content-Type':'application/json', 'X-CSRF-Token':'synthetic-csrf'})
                    response = connection.getresponse()
                    responses.append(json.loads(response.read()))
                    connection.close()
            self.assertTrue(all(result['ok'] for result in responses), responses)
            self.assertIn('context', responses[0])
            self.assertIn('compaction', responses[1])
            self.assertFalse(responses[2]['probes_network'])
            self.assertIn('network_tools', responses[2])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == '__main__':
    unittest.main()
