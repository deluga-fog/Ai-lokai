"""Synthetic checks for cross-session state and no uncertain automatic retry."""
import unittest
import json
from unittest import mock

import agent


class RequestStateTests(unittest.TestCase):
    def test_search_and_fetch_caches_do_not_leak_between_turns(self):
        a, b = {}, {}
        item = {'title':'synthetic', 'url':'https://example.org/a', 'snippet':'test'}
        with mock.patch.object(agent, 'search_web', return_value=([item], 'fake')) as search, \
             mock.patch.object(agent, 'read_url', return_value='# Synthetic\ntext') as fetch:
            for session in (a, b, a):
                with agent.turn_runtime_scope(session):
                    self.assertIn('Результаты поиска', agent.tool_web_search('synthetic query'))
                    self.assertIn('УЖЕ выполнялся', agent.tool_web_search('synthetic query'))
                    self.assertEqual(agent.tool_web_fetch('https://example.org/a'), '# Synthetic\ntext')
                    self.assertIn('УЖЕ загружалась', agent.tool_web_fetch('https://example.org/a'))
            self.assertEqual(search.call_count, 3)
            self.assertEqual(fetch.call_count, 3)

    def test_disabled_vision_removes_previous_images_from_both_model_payloads(self):
        messages = [{'role':'user', 'content':[{'type':'text','text':'hello'},
                    {'type':'image_url','image_url':{'url':'data:image/png;base64,c2VjcmV0'}}]}]
        payloads = []
        def plain(request, timeout):
            payloads.append(json.loads(request.data))
            return {'choices':[{'message':{'content':'ok'}, 'finish_reason':'stop'}]}
        def stream(request, *_args):
            payloads.append(json.loads(request.data))
            return ('ok', '')
        with agent.session_tool_scope({'disabled_components':['vision']}), \
             mock.patch.object(agent, 'WEB_MODE', False), \
             mock.patch.object(agent, '_open_model_json', side_effect=plain), \
             mock.patch.object(agent, '_stream_chat_read', side_effect=stream), \
             mock.patch.object(agent, '_Cancel') as cancel:
            cancel.return_value.start.return_value = mock.Mock(hit=False)
            self.assertEqual(agent._call_model_plain('http://127.0.0.1:1/v1', 'fake', messages), 'ok')
            self.assertEqual(agent._stream_chat('http://127.0.0.1:1/v1', 'fake', messages, 1, mock.Mock()), ('ok',''))
        self.assertEqual(len(payloads), 2)
        self.assertNotIn('c2VjcmV0', json.dumps(payloads))
        self.assertIn('c2VjcmV0', json.dumps(messages))  # no destructive history edit
        self.assertIn('vision отключён', json.dumps(payloads, ensure_ascii=False))

    def test_failed_compaction_is_not_retried_across_turns_of_same_session(self):
        a, b = {}, {}
        messages = [{'role':'system','content':'s'}, {'role':'user','content':'old'},
                    {'role':'assistant','content':'old reply'}, {'role':'user','content':'current'}]
        with mock.patch.object(agent, 'CONTEXT_HINT', 100), \
             mock.patch.object(agent, '_ctx_used', return_value=100), \
             mock.patch.object(agent, '_est_tokens', side_effect=lambda ms: len(ms)*20), \
             mock.patch.object(agent, '_summarize_with_model', side_effect=agent.ModelError('ambiguous')) as summary:
            for _ in range(2):
                with agent.turn_runtime_scope(a):
                    with self.assertRaises(agent.ModelError):
                        agent._auto_compact(messages, 'http://127.0.0.1:1/v1', 'fake', force=True)
            self.assertEqual(summary.call_count, 1)
            with agent.turn_runtime_scope(b):
                with self.assertRaises(agent.ModelError):
                    agent._auto_compact(messages, 'fake', 'fake', force=True)
            self.assertEqual(summary.call_count, 2)
            with agent.turn_runtime_scope(a):
                with self.assertRaises(agent.ModelError):
                    agent._auto_compact(messages, 'fake', 'fake', force=True, manual=True)
            self.assertEqual(summary.call_count, 3)  # explicit manual action only
            self.assertNotIn('_b1_runtime', b.get('messages', {}))


if __name__ == '__main__':
    unittest.main()
