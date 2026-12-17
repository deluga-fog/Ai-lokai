import io
import json
import os
import unittest
import urllib.error
from unittest import mock

import agent
import arena_launch
import web_app


class Response:
    status = 200
    def __init__(self, body, content_type='application/json'):
        self.body = io.BytesIO(body)
        self.headers = {'Content-Type': content_type}
    def __enter__(self): return self
    def __exit__(self, *args): self.body.close()
    def read(self, *args): return self.body.read(*args)
    def __iter__(self): return iter(self.body)


class ArenaTests(unittest.TestCase):
    def test_key_only_for_official_https_origin(self):
        with mock.patch.object(agent, '_ARENA_API_KEY', 'test-secret'), mock.patch.dict(os.environ, {'LLM_API_KEY': ''}):
            self.assertEqual(agent._auth_headers('https://api.arena.ai/v1')['Authorization'], 'Bearer test-secret')
            for url in ('http://api.arena.ai/v1', 'https://api.arena.ai.evil.test/v1',
                        'https://api.arena.ai:444/v1', 'http://127.0.0.1:5001/v1',
                        'https://user@api.arena.ai/v1'):
                self.assertEqual(agent._auth_headers(url), {})

    def test_plain_model_request_tools_and_default_tokens(self):
        calls = []
        def send(req, timeout):
            calls.append((req, json.loads(req.data)))
            return {'choices': [{'message': {'content': 'привет'}, 'finish_reason': 'stop'}]}
        with mock.patch.object(agent, '_ARENA_API_KEY', 'test-secret'), \
             mock.patch.object(agent, '_open_model_json', side_effect=send), \
             mock.patch.object(agent, 'MAX_ANSWER_TOKENS', -1), \
             mock.patch.object(agent, 'NATIVE_TOOLS', True), mock.patch.object(agent, 'NATIVE_TOOLS_OK', True):
            self.assertEqual(agent._call_model_plain('https://api.arena.ai/v1', 'arena-auto', [{'role':'user','content':'hi'}]), 'привет')
        req, payload = calls[0]
        self.assertEqual(req.full_url, 'https://api.arena.ai/v1/chat/completions')
        self.assertEqual(req.get_header('Authorization'), 'Bearer test-secret')
        self.assertEqual(payload['model'], 'arena-auto')
        self.assertNotIn('max_tokens', payload)
        self.assertNotIn('cache_prompt', payload)
        self.assertIn('tools', payload)

    def test_stream_response_and_native_tool(self):
        events = [
            {'choices':[{'delta':{'reasoning_content':'thinking'},'finish_reason':None}]},
            {'choices':[{'delta':{'tool_calls':[{'index':0,'function':{'name':'blender','arguments':'{"action":"versions"}'}}]},'finish_reason':'tool_calls'}]},
        ]
        stream = b''.join(('data: ' + json.dumps(e) + '\n\n').encode() for e in events) + b'data: [DONE]\n\n'
        cancel = mock.Mock(hit=False)
        progress = mock.Mock()
        with mock.patch.object(agent, '_open_url_with_cancel', return_value=Response(stream, 'text/event-stream')):
            content, reasoning = agent._stream_chat_read(mock.Mock(), 3, progress, cancel)
        self.assertIn('blender', content)
        self.assertIn('versions', content)
        self.assertEqual(reasoning, 'thinking')

    def test_launch_passes_key_via_environment_and_no_local_secret(self):
        fake_env = {'ARENA_API_KEY': 'test-secret', 'LLM_API_KEY': 'other'}
        with mock.patch.dict(os.environ, fake_env, clear=True), \
             mock.patch('builtins.input', side_effect=['y', '1', '']), \
             mock.patch.object(arena_launch, 'list_models', return_value=['arena-auto']), \
             mock.patch.object(arena_launch.subprocess, 'Popen') as process:
            process.return_value.wait.return_value = 0
            self.assertEqual(arena_launch.main(), 0)
        env = process.call_args.kwargs['env']
        self.assertEqual(env['LLM_BASE_URL'], 'https://api.arena.ai/v1')
        self.assertEqual(env['LLM_MODEL'], 'arena-auto')
        self.assertNotIn('ARENA_API_KEY', env)
        self.assertEqual(env['ARENA_KEY_STDIN'], '1')
        process.return_value.stdin.write.assert_called_once_with(b'test-secret\n')
        self.assertNotIn('LLM_API_KEY', env)
        self.assertNotIn('test-secret', str(process.call_args.args))

    def test_arena_auth_error_is_clear_and_not_retried(self):
        err = urllib.error.HTTPError('https://api.arena.ai/v1/chat/completions', 401,
                                     'Unauthorized', {}, io.BytesIO(b'bad key'))
        with mock.patch.object(agent, '_open_model_json', side_effect=err) as call:
            with self.assertRaisesRegex(agent.ModelError, 'Arena API отклонил доступ'):
                agent._call_model_plain('https://api.arena.ai/v1', 'arena-auto', [])
        self.assertEqual(call.call_count, 1)

    def test_real_empty_length_response_stops_without_tool_or_retry(self):
        response = {'choices': [{'finish_reason': 'length', 'index': 0,
                                 'message': {'content': '', 'role': 'assistant'}}],
                    'model': 'arena-router', 'usage': {'completion_tokens': 32,
                    'completion_tokens_details': {'reasoning_tokens': 32},
                    'cost': 0.000591, 'prompt_tokens': 37, 'total_tokens': 69}}
        with mock.patch.object(agent, '_open_model_json', return_value=response) as req:
            with self.assertRaisesRegex(agent.ModelError, 'лимита токенов'):
                agent._call_model_plain('https://api.arena.ai/v1', 'arena-auto', [])
        self.assertEqual(req.call_count, 1)

    def test_stream_length_never_executes_or_retries(self):
        event = {'choices':[{'delta':{}, 'finish_reason':'length'}]}
        stream = ('data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n').encode()
        request = mock.Mock(full_url='https://api.arena.ai/v1/chat/completions')
        with mock.patch.object(agent, '_open_url_with_cancel', return_value=Response(stream, 'text/event-stream')):
            with self.assertRaisesRegex(agent.ModelError, 'лимита токенов'):
                agent._stream_chat_read(request, 3, mock.Mock(), mock.Mock(hit=False))

    def test_stream_error_does_not_fall_back_to_paid_request(self):
        with mock.patch.object(agent, 'STREAM', True), \
             mock.patch.object(agent, '_stream_chat', side_effect=OSError('disconnect')), \
             mock.patch.object(agent, '_call_model_plain') as plain:
            with self.assertRaisesRegex(agent.ModelError, 'повтор отключён'):
                agent.call_model('https://api.arena.ai/v1', 'arena-auto', [])
            plain.assert_not_called()

    def test_no_redirect_follow_for_arena(self):
        handler = agent._NoArenaRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, 'redirect', {}, 'https://example.test/'))

    def test_web_readiness_sends_arena_key(self):
        state = object.__new__(web_app.WebManager)
        state.base_url = 'https://api.arena.ai/v1'
        opener = mock.Mock()
        opener.open.return_value = Response(b'{}')
        with mock.patch.object(agent, '_ARENA_API_KEY', 'test-secret'), \
             mock.patch.object(web_app.urllib.request, 'build_opener', return_value=opener):
            self.assertTrue(state.model_readiness()['ready'])
        self.assertEqual(opener.open.call_args.args[0].get_header('Authorization'), 'Bearer test-secret')


if __name__ == '__main__': unittest.main()
