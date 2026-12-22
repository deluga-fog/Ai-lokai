"""Registry consistency in legacy modes, not project isolation or module installation."""
import unittest
from unittest import mock
from pathlib import Path

import agent


class RegistryTests(unittest.TestCase):
    def test_metadata_schema_and_handlers_are_consistent(self):
        schemas = list(agent.TOOLS_SCHEMA)
        names = [item['function']['name'] for item in schemas]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(agent.TOOL_REGISTRY))
        self.assertEqual(set(names), set(agent.TOOL_ARG_KEYS))
        for name, tool in agent.TOOL_REGISTRY.items():
            self.assertEqual(tool.id, name)
            self.assertEqual(tool.schema['function']['name'], name)
            self.assertTrue(callable(tool.handler))
            self.assertIn('small', tool.profile_prompts)
            self.assertIn('medium', tool.profile_prompts)
            self.assertIn('api', tool.profile_prompts)
            self.assertTrue(tool.permission)
            self.assertTrue(tool.instructions)

    def test_report_uses_same_policy_as_schemas_and_is_a_copy(self):
        with agent.session_tool_scope({'disabled_components': ['coding']}):
            report = {item['id']: item for item in agent.capability_report()}
            self.assertEqual(report['run_command']['unavailable_reason'], 'disabled_for_session')
            self.assertFalse(report['run_command']['available'])
            self.assertEqual({name for name, item in report.items() if item['available']},
                             {schema['function']['name'] for schema in agent._tools_schema_for_mode()})
            report['run_command']['schema']['function']['name'] = 'mutated'
            self.assertEqual(agent.TOOL_REGISTRY['run_command'].schema['function']['name'], 'run_command')

    def test_blender_disabled_is_absent_and_denied_before_handler(self):
        with mock.patch.object(agent, 'BLENDER_MODE', False), \
             mock.patch.object(agent, 'tool_blender') as handler:
            self.assertNotIn('blender', [s['function']['name'] for s in agent._tools_schema_for_mode()])
            result = agent.run_tool({'name':'blender', 'args':{'action':'versions'}}, False)
            self.assertIn('только в режиме Blender', result)
            handler.assert_not_called()

    def test_uninstalled_blender_is_absent_and_denied(self):
        with mock.patch.object(agent, 'BLENDER_MODE', True), \
             mock.patch.object(agent, '_blender_component_present', return_value=False), \
             mock.patch.object(agent, 'tool_blender') as handler:
            self.assertNotIn('blender', [s['function']['name'] for s in agent._tools_schema_for_mode()])
            self.assertNotIn('Режим Blender: инструмент blender', agent.system_prompt_for_workspace(Path('/tmp')))
            result = agent.run_tool({'name':'blender', 'args':{'action':'versions'}}, False)
            self.assertIn('не установлен', result)
            handler.assert_not_called()

    def test_stale_subagent_request_is_owner_cancelled_without_launching_a_model(self):
        with mock.patch.object(agent, 'call_model', side_effect=AssertionError('child model must not launch')):
            result = agent.run_tool({'name': 'run_agent', 'args': {'task': 'legacy request'}}, False)
        self.assertIn('отменён владельцем миграции Fix4', result)
        self.assertNotIn('run_agent', agent.TOOL_REGISTRY)

    def test_disabled_coding_is_not_in_prompt_schema_or_executed(self):
        with mock.patch.object(agent, 'BLENDER_MODE', False), \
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

    def test_unavailable_vision_filtered_in_prompt_schema_skills_and_dispatch(self):
        with mock.patch.object(agent, 'BLENDER_MODE', True), \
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
        with mock.patch.object(agent, 'is_vision_enabled', return_value=True):
            self.assertIn('read_image', [x['function']['name'] for x in agent._tools_schema_for_mode()])
            self.assertIn('read_image/SKILL.md', agent.system_prompt_for_workspace(Path('/tmp')))

    def test_image_generation_and_yolo_autolabel_are_removed(self):
        self.assertFalse(hasattr(agent, 'PROMPT_MODE'))
        self.assertNotIn('make_image', agent.TOOL_REGISTRY)
        self.assertNotIn('yolo_autolabel', agent.TOOL_REGISTRY)
        root = Path(agent.__file__).resolve().parent
        for filename in ('gen_anime.bat', 'gen_anime_chain_fixed.bat', 'gen_anime_img2img.bat',
                         'gen_anime_sequence.bat', 'yolo_autolabel.py', 'yolo_autolabel.bat'):
            self.assertFalse((root / filename).exists(), filename)
        demo_catalog = (root / 'windows_app/frontend/services/modules-demo.js').read_text(encoding='utf-8')
        self.assertNotIn('Генерация изображений', demo_catalog)
        self.assertNotIn('id: "images"', demo_catalog)
        for removed_mode in ('animagine_prompt', 'prompt', '2'):
            with mock.patch.dict(agent.os.environ, {'AI_WORK_MODE': removed_mode}):
                self.assertEqual(agent._load_work_mode(), 'chat')


if __name__ == '__main__': unittest.main()
