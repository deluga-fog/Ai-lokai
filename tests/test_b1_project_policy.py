"""Static project restrictions are shared across chats and fail closed."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
import project_policy


class ProjectPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patch = mock.patch.object(agent, 'project_data_root', return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_shared_policy_session_union_and_runtime_changes(self):
        pid, _ = project_policy.create_policy(self.root, ['web'])
        for session in ({'project_id':pid}, {'project_id':pid, 'disabled_components':['coding']}):
            with agent.session_tool_scope(session):
                self.assertNotIn('web_search', [s['function']['name'] for s in agent._tools_schema_for_mode()])
                self.assertEqual(agent._tool_unavailable_reason('web_search'), 'disabled_for_project')
                self.assertNotIn('web_search', agent.system_prompt_for_workspace(self.root))
                if session.get('disabled_components'):
                    self.assertFalse(agent._tool_available('run_command'))
        with agent.session_tool_scope({'project_id':pid}):
            project_policy.write_policy(self.root, pid, ['web', 'coding'])
            self.assertFalse(agent._tool_available('run_command'))
        with agent.session_tool_scope({}):
            self.assertTrue(agent._tool_available('run_command'))

    def test_invalid_missing_and_symlink_fail_closed(self):
        for pid in ('../bad', 'f'*32, None):
            self.assertEqual(project_policy.read_policy(self.root, pid), project_policy.COMPONENTS)
        pid, _ = project_policy.create_policy(self.root, [])
        path = self.root/'projects'/f'{pid}.json'
        path.write_text('{broken', encoding='utf-8')
        self.assertEqual(project_policy.read_policy(self.root, pid), project_policy.COMPONENTS)
        path.unlink()
        try:
            path.symlink_to(self.root/'outside')
        except OSError:
            return
        self.assertEqual(project_policy.read_policy(self.root, pid), project_policy.COMPONENTS)
        with self.assertRaises(ValueError):
            project_policy.write_policy(self.root, pid, [])

    def test_list_policies_uses_fail_closed_gate(self):
        self.assertEqual(project_policy.list_policies(self.root), [])
        pid, _ = project_policy.create_policy(self.root, ['web'])
        other, _ = project_policy.create_policy(self.root, [])
        (self.root / 'projects' / f'{other}.json').write_text('{bad', encoding='utf-8')
        policies = {item['id']: item['disabled_components'] for item in project_policy.list_policies(self.root)}
        self.assertEqual(policies[pid], ['web'])
        self.assertEqual(policies[other], sorted(project_policy.COMPONENTS))

    def test_scope_restores_on_exception(self):
        pid, _ = project_policy.create_policy(self.root, ['coding'])
        with self.assertRaises(RuntimeError):
            with agent.session_tool_scope({'project_id':pid}):
                self.assertFalse(agent._tool_available('run_command'))
                raise RuntimeError()
        self.assertTrue(agent._tool_available('run_command'))

    def test_save_load_reference_and_legacy(self):
        pid, _ = project_policy.create_policy(self.root, ['web'])
        with mock.patch.object(agent, 'chat_dir', return_value=self.root), \
             mock.patch.object(agent, '_prepare_session_workspace'):
            session = {'id':'test', 'messages':[], 'project_id':pid}
            self.assertTrue(agent.save_session(session))
            self.assertEqual(agent.load_session('test')['project_id'], pid)
            session.pop('project_id')
            self.assertTrue(agent.save_session(session))
            self.assertNotIn('project_id', agent.load_session('test'))


if __name__ == '__main__':
    unittest.main()
