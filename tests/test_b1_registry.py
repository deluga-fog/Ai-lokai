"""Registry consistency in legacy modes, not project isolation or module installation."""
import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import agent


class RegistryTests(unittest.TestCase):
    def test_metadata_schema_and_handlers_are_consistent(self):
        schemas = [*agent.TOOLS_SCHEMA, agent.BLENDER_SCHEMA]
        names = [item['function']['name'] for item in schemas]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(agent.TOOL_REGISTRY))
        self.assertEqual(set(names), set(agent.TOOL_ARG_KEYS))
        for name, tool in agent.TOOL_REGISTRY.items():
            self.assertEqual(tool.id, name)
            self.assertEqual(tool.schema['function']['name'], name)
            self.assertTrue(callable(getattr(agent, tool.handler)))
            self.assertTrue(tool.permission)
            self.assertTrue(tool.instructions)

    def test_report_uses_same_policy_as_schemas_and_is_a_copy(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             agent.session_tool_scope({'disabled_components': ['coding']}):
            report = {item['id']: item for item in agent.capability_report()}
            self.assertEqual(report['run_command']['unavailable_reason'], 'disabled_for_session')
            self.assertFalse(report['run_command']['available'])
            self.assertEqual({name for name, item in report.items() if item['available']},
                             {schema['function']['name'] for schema in agent._tools_schema_for_mode()})
            report['run_command']['schema']['function']['name'] = 'mutated'
            self.assertEqual(agent.TOOL_REGISTRY['run_command'].schema['function']['name'], 'run_command')

    def test_blender_disabled_is_absent_and_denied_before_handler(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', False), \
             mock.patch.object(agent, 'tool_blender') as handler:
            self.assertNotIn('blender', [s['function']['name'] for s in agent._tools_schema_for_mode()])
            result = agent.run_tool({'name':'blender', 'args':{'action':'versions'}}, False)
            self.assertIn('только в режиме Blender', result)
            handler.assert_not_called()

    def test_uninstalled_blender_is_absent_and_denied(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=False), \
             mock.patch.object(agent, 'tool_blender') as handler:
            self.assertNotIn('blender', [s['function']['name'] for s in agent._tools_schema_for_mode()])
            self.assertNotIn('Режим Blender: инструмент blender', agent.system_prompt_for_workspace(Path('/tmp')))
            result = agent.run_tool({'name':'blender', 'args':{'action':'versions'}}, False)
            self.assertIn('не установлен', result)
            handler.assert_not_called()

    def test_subagent_stale_blender_call_is_denied(self):
        stale = '<tool>' + json.dumps({'name':'blender','args':{'action':'versions'}}) + '</tool>'
        seen = []
        def fake_model(_base, _model, messages, **kwargs):
            seen.append(list(messages))
            return stale if len(seen) == 1 else 'готово'
        with tempfile.TemporaryDirectory() as path, \
             mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', False), \
             mock.patch.object(agent, '_INTERRUPTED', {'flag':False}), \
             mock.patch.object(agent, 'RUNTIME', {'base_url':'', 'model':'fake', 'yolo':False}), \
             mock.patch.object(agent, 'call_model', side_effect=fake_model), \
             mock.patch.object(agent, 'tool_blender') as handler:
            self.assertEqual(agent.tool_run_agent('тест', path), 'готово')
            self.assertIn('только в режиме Blender', str(seen[1]))
            handler.assert_not_called()

    def test_disabled_coding_is_not_in_prompt_schema_or_executed(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', False), \
             mock.patch.object(agent, 'tool_run_command') as handler, \
             agent.session_tool_scope({'disabled_components':['coding']}):
            prompt = agent.system_prompt_for_workspace(Path('/tmp'))
            names = [schema['function']['name'] for schema in agent._tools_schema_for_mode()]
            for name in ('run_command', 'write_file', 'run_tests'):
                self.assertNotIn(name, names)
                self.assertNotIn(name, prompt)
            self.assertIn('программирование', prompt)
            result = agent.run_tool({'name':'run_command','args':{'command':'echo hi'}}, False)
            self.assertIn('отключён', result)
            handler.assert_not_called()

    def test_disabled_coding_restriction_propagates_to_subagent(self):
        stale = '<tool>' + json.dumps({'name':'run_command','args':{'command':'echo hi'}}) + '</tool>'
        seen = []
        def fake_model(_base, _model, messages, **kwargs):
            seen.append(list(messages))
            return stale if len(seen) == 1 else 'готово'
        with tempfile.TemporaryDirectory() as path, \
             mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', False), \
             mock.patch.object(agent, '_INTERRUPTED', {'flag':False}), \
             mock.patch.object(agent, 'RUNTIME', {'base_url':'', 'model':'fake', 'yolo':False}), \
             mock.patch.object(agent, 'call_model', side_effect=fake_model), \
             mock.patch.object(agent, 'tool_run_command') as handler, \
             agent.session_tool_scope({'disabled_components':['coding']}):
            self.assertEqual(agent.tool_run_agent('тест', path), 'готово')
            self.assertNotIn('run_command', seen[0][0]['content'])
            self.assertIn('отключён', str(seen[1]))
            handler.assert_not_called()

    def test_unavailable_vision_filtered_in_prompt_schema_skills_and_dispatch(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=True), \
             mock.patch.object(agent, 'is_vision_enabled', return_value=False), \
             mock.patch.object(agent, 'tool_read_image') as handler:
            self.assertNotIn('read_image', [x['function']['name'] for x in agent._tools_schema_for_mode()])
            self.assertEqual(agent._tool_unavailable_reason('read_image'), 'vision_not_configured')
            prompt = agent.system_prompt_for_workspace(Path('/tmp'))
            self.assertNotIn('read_image', prompt)
            self.assertIn('Режим Blender: инструмент blender', prompt)
            self.assertIn('отключён', agent.run_tool({'name':'read_image','args':{'path':'x'}}, False))
            handler.assert_not_called()

    def test_available_vision_appears_in_prompt_schema_and_skills(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'is_vision_enabled', return_value=True):
            self.assertIn('read_image', [x['function']['name'] for x in agent._tools_schema_for_mode()])
            self.assertIn('read_image/SKILL.md', agent.system_prompt_for_workspace(Path('/tmp')))

    def test_subagent_does_not_advertise_unavailable_vision(self):
        seen = []
        def model(_base, _model, messages, **kwargs):
            seen.append(messages[0]['content'])
            return 'готово'
        with tempfile.TemporaryDirectory() as path, \
             mock.patch.object(agent, 'PROMPT_MODE', False), \
             mock.patch.object(agent, 'is_vision_enabled', return_value=False), \
             mock.patch.object(agent, '_INTERRUPTED', {'flag':False}), \
             mock.patch.object(agent, 'RUNTIME', {'base_url':'', 'model':'fake', 'yolo':False}), \
             mock.patch.object(agent, 'call_model', side_effect=model):
            self.assertEqual(agent.tool_run_agent('тест', path), 'готово')
        self.assertNotIn('read_image', seen[0])
        self.assertIn('run_command', seen[0])

    def test_prompt_mode_is_restricted_in_both_schema_and_dispatch(self):
        with mock.patch.object(agent, 'PROMPT_MODE', True), \
             mock.patch.object(agent, 'tool_run_command') as handler:
            self.assertEqual({s['function']['name'] for s in agent._tools_schema_for_mode()}, {'web_search','web_fetch'})
            result = agent.run_tool({'name':'run_command','args':{'command':'echo test'}}, False)
            self.assertIn('разрешены только web_search', result)
            handler.assert_not_called()


if __name__ == '__main__': unittest.main()
