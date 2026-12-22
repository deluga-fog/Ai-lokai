"""B2 launcher and synthetic OpenAI-compatible stream; no real provider."""
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from zipfile import ZipFile

import agent

_BUILDER_PATH = Path(__file__).resolve().parents[1] / 'windows_app' / 'tests' / 'build_b2_test_archive.py'
_BUILDER_SPEC = importlib.util.spec_from_file_location('b2_source_builder_test', _BUILDER_PATH)
B2_ARCHIVE_BUILDER = importlib.util.module_from_spec(_BUILDER_SPEC)
_BUILDER_SPEC.loader.exec_module(B2_ARCHIVE_BUILDER)
import b2_launch
import web_app


class Response:
    status = 200
    headers = {'Content-Type': 'text/event-stream'}
    def __init__(self, chunks): self.body = io.BytesIO(chunks)
    def __enter__(self): return self
    def __exit__(self, *_): self.body.close()
    def __iter__(self): return iter(self.body)


def sse(*objects):
    return b''.join(('data: ' + json.dumps(obj) + '\n\n').encode() for obj in objects)


class B2LocalTests(unittest.TestCase):
    def test_b2_source_archive_keeps_desktop_and_excludes_retired_entrypoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / 'B2_DESKTOP_TEST.zip'
            _, files = B2_ARCHIVE_BUILDER.build_archive(archive_path)
            shipped = set(files)
            self.assertTrue({
                'B2_START.bat', 'docs/guides/B2_README_RU.md', 'b2_launch.py', 'web_app.py', 'agent.py', 'pick_model.py',
                'agent_modules/__init__.py', 'agent_modules/loader.py', 'agent_modules/terminal_ui.py',
                'agent_modules/permissions.py', 'agent_modules/command_execution.py', 'agent_modules/tools.py',
                'agent_modules/web_tools.py', 'agent_modules/model_client.py', 'agent_modules/prompts.py',
                'agent_modules/agent_loop.py', 'agent_modules/tool_calls.py', 'agent_modules/tools_registry.py',
                'prompts/small.md', 'prompts/medium.md', 'prompts/api.md',
                'tools/run_command/manifest.json', 'tools/run_command/handler.py',
                'tools/write_file/manifest.json', 'tools/download_file/manifest.json',
                'tools/web_search/manifest.json', 'tools/web_fetch/manifest.json',
                'tools/run_tests/manifest.json', 'tools/read_image/manifest.json',
                'tools/blender/manifest.json', 'tools/blender/handler.py',
                'runtime_paths.py', 'windows_app/frontend/index.html',
                'windows_app/frontend/app.js', 'windows_app/backend/adapter.py',
                'windows_app/backend/model_lifecycle.py', 'windows_app/backend/arena_provider.py',
                'windows_app/backend/credential_store.py',
            } <= shipped)
            for tool_id in ("run_command", "write_file", "download_file", "web_search",
                            "web_fetch", "run_tests", "read_image", "blender"):
                package_files = {f"tools/{tool_id}/manifest.json", f"tools/{tool_id}/handler.py",
                                 f"tools/{tool_id}/tests/test_package.py"}
                package_files.update(f"tools/{tool_id}/prompts/{profile}.md"
                                     for profile in ("small", "medium", "api"))
                with self.subTest(tool_package=tool_id):
                    self.assertTrue(package_files <= shipped, sorted(package_files - shipped))
            retired = {
                '2_START_AGENT.bat', '3_ONE_CLICK_ALL.bat', '4_START_ARENA.bat', 'START_AI.bat',
                'one_click.py', 'arena_launch.py', 'launcher_common.py', 'web_ui.html',
                'web/static/app.js', 'web/static/app.css',
                'windows_app/frontend/live.html', 'windows_app/frontend/live.js', 'windows_app/frontend/live.css',
            }
            self.assertTrue(retired.isdisjoint(shipped), sorted(retired & shipped))
            self.assertFalse(any(name.startswith('web/') for name in shipped))
            with ZipFile(archive_path) as archive:
                self.assertIsNone(archive.testzip())

    def test_launcher_forces_local_provider_and_isolated_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = b2_launch.b2_environment(Path(tmp), {'LLM_BASE_URL':'https://paid.example/v1',
                'LLM_API_KEY':'secret', 'ARENA_API_KEY':'secret', 'AI_CHAT_DIR':'other',
                'AGENT_WORKSPACE_DIR':'other', 'AI_NO_STREAM':'1', 'PYTHONPATH':'other', 'PATH':'kept'})
            self.assertEqual(env['LLM_BASE_URL'], 'http://127.0.0.1:5001/v1')
            self.assertNotIn('LLM_API_KEY', env)
            self.assertNotIn('ARENA_API_KEY', env)
            self.assertNotIn('PYTHONPATH', env)
            self.assertNotIn('AI_NO_STREAM', env)
            self.assertEqual(env['AI_WEB_PORT'], '18765')
            self.assertEqual(env['AI_WEB_EXACT_PORT'], '1')
            self.assertEqual(env['AGENT_WORKSPACE_DIR'], str(Path(tmp) / 'B2_DATA/workspaces'))
            self.assertEqual(env['AI_CHAT_DIR'], str(Path(tmp) / 'B2_DATA/chats'))
            self.assertEqual(env['AI_PERMISSIONS'], str(Path(tmp) / 'B2_DATA/permissions.json'))

    def test_launcher_rejects_redirected_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'copy'; root.mkdir()
            outside = Path(tmp) / 'outside'; outside.mkdir()
            try: (root / 'B2_DATA').symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError): self.skipTest('symlinks unavailable')
            with self.assertRaises(ValueError): b2_launch.b2_environment(root, {})

    def test_real_usage_event_and_incomplete_stream(self):
        events = []
        data = sse({'choices':[{'delta':{'content':'partial'}, 'finish_reason':None}],
                    'usage':{'prompt_tokens':7, 'completion_tokens':3, 'total_tokens':10}})
        cancel = mock.Mock(hit=False)
        req = mock.Mock(full_url='http://127.0.0.1:5001/v1/chat/completions')
        with mock.patch.object(agent, '_open_url_with_cancel', return_value=Response(data)), \
             mock.patch.object(agent, '_ui_event', side_effect=lambda kind, **kw: events.append((kind, kw))), \
             mock.patch.object(agent, 'WEB_MODE', False):
            self.assertEqual(agent._stream_chat_read(req, 1, agent._StreamProgress(), cancel), ('partial', ''))
        self.assertIn(('generation_usage', {'prompt_tokens':7, 'completion_tokens':3, 'total_tokens':10}), events)
        self.assertIn(('generation_finished', {'finish_reason':'connection_error'}), events)

    def test_non_stream_exact_usage_is_reported_and_quiet_calls_are_suppressed(self):
        response = {
            'choices':[{'message':{'role':'assistant','content':'synthetic answer'},'finish_reason':'stop'}],
            'usage':{
                'prompt_tokens':7, 'completion_tokens':3, 'total_tokens':10,
                'reasoning_tokens':99, 'completion_tokens_details':{'reasoning_tokens':2},
                'cached_tokens':4,
            },
        }
        events = []
        with (
            mock.patch.object(agent, 'WEB_MODE', True),
            mock.patch.object(agent, 'DESKTOP_GENERATION_OPTIONS', None),
            mock.patch.object(agent, '_open_model_json', return_value=response),
            mock.patch.object(agent, '_ui_event', side_effect=lambda kind, **kw: events.append((kind, kw))),
        ):
            self.assertEqual(agent._call_model_plain('http://127.0.0.1:5001/v1', 'fake', [], with_tools=False),
                             'synthetic answer')
            self.assertIn(('generation_usage', {
                'prompt_tokens':7, 'completion_tokens':3, 'total_tokens':10, 'reasoning_tokens':2,
            }), events)
            events.clear()
            self.assertEqual(agent._call_model_plain('http://127.0.0.1:5001/v1', 'fake', [],
                                                     with_tools=False, quiet=True), 'synthetic answer')
            self.assertFalse(any(kind == 'generation_usage' for kind, _ in events))

    def test_model_readiness_reports_provider_name_without_assuming_json(self):
        class Ready:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self, *_): return b'{"data":[{"id":"synthetic-model"}]}'
        manager = object.__new__(web_app.WebManager)
        manager.base_url = 'http://127.0.0.1:5001/v1'
        with mock.patch.object(web_app.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value = Ready()
            result = manager.model_readiness()
        self.assertTrue(result['ready'])
        self.assertEqual(result['model_id'], 'synthetic-model')


if __name__ == '__main__': unittest.main()
