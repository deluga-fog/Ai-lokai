"""Unconfirmed tool attempts must not become executable calls or silent retries."""
import io
import json
import unittest
from unittest import mock

import agent


class StreamResponse:
    headers = {'Content-Type': 'text/event-stream'}
    def __init__(self, events, fail=False):
        self.events = events
        self.fail = fail
    def __enter__(self): return self
    def __exit__(self, *args): return None
    def __iter__(self):
        for obj in self.events:
            yield ('data: ' + json.dumps(obj) + '\n').encode()
        if self.fail:
            raise OSError('synthetic connection drop')


def chunk(delta, finish=None):
    return {'choices': [{'delta': delta, 'finish_reason': finish}]}


class IncompleteToolTests(unittest.TestCase):
    def read_stream(self, events, fail=False):
        response = StreamResponse(events, fail)
        cancel = mock.Mock(hit=False)
        request = mock.Mock(full_url='http://127.0.0.1:1/v1/chat/completions')
        with mock.patch.object(agent, '_open_url_with_cancel', return_value=response), \
             mock.patch.object(agent, 'WEB_MODE', False), \
             mock.patch.object(agent, 'INJECT', {'cut': False}):
            return agent._stream_chat_read(request, 1, mock.Mock(), cancel)

    def test_native_tool_without_terminal_or_with_length_is_rejected(self):
        delta = {'tool_calls':[{'index':0, 'function':{'name':'run_command', 'arguments':'{"command":"echo hi"}'}}]}
        for reason in (None, 'length'):
            with self.subTest(reason=reason), self.assertRaises(agent.IncompleteToolCall):
                self.read_stream([chunk(delta, reason)])

    def test_text_tool_after_connection_drop_is_rejected(self):
        text = '<tool>{"name":"run_command","args":{"command":"echo hi"}}</tool>'
        with self.assertRaises(agent.IncompleteToolCall):
            self.read_stream([chunk({'content':text})], fail=True)

    def test_unterminated_text_tool_is_rejected_even_if_it_has_no_parseable_call(self):
        with self.assertRaises(agent.IncompleteToolCall):
            self.read_stream([chunk({'content':'<tool>{"name":"run_command"'})])

    def test_confirmed_tool_still_passes_and_plain_partial_text_is_retained(self):
        text = '<tool>{"name":"run_command","args":{"command":"echo hi"}}</tool>'
        self.assertEqual(self.read_stream([chunk({'content':text}, 'stop')])[0], text)
        self.assertEqual(self.read_stream([chunk({'content':'partial text'})], fail=True)[0], 'partial text')

    def test_non_stream_incomplete_tool_is_rejected(self):
        response = {'choices':[{'finish_reason':'length', 'message':{'content':'<tool>{"name":"run_command","args":{"command":"echo hi"}}</tool>'}}]}
        with mock.patch.object(agent, '_open_model_json', return_value=response):
            with self.assertRaises(agent.IncompleteToolCall):
                agent._call_model_plain('http://127.0.0.1:1/v1', 'fake', [])

    def test_connection_error_does_not_fallback_even_for_local_proxy(self):
        for url in ('http://127.0.0.1:1234/v1', 'https://remote.invalid/v1'):
            with self.subTest(url=url), mock.patch.object(agent, 'STREAM', True), \
                 mock.patch.object(agent, '_stream_chat', side_effect=OSError('uncertain')), \
                 mock.patch.object(agent, '_call_model_plain') as plain:
                with self.assertRaises(agent.ModelError):
                    agent.call_model(url, 'fake', [])
                plain.assert_not_called()

    def test_empty_stream_does_not_trigger_plain_fallback(self):
        with mock.patch.object(agent, 'STREAM', True), \
             mock.patch.object(agent, '_stream_chat', return_value=('', '')), \
             mock.patch.object(agent, '_call_model_plain') as plain, \
             mock.patch.object(agent, 'WEB_MODE', False), \
             mock.patch.object(agent, 'INJECT', {'cut': False, 'buf':bytearray(), 'queue':[], 'after_cr':False}):
            self.assertEqual(agent.call_model('http://127.0.0.1:1234/v1', 'fake', []), '')
            plain.assert_not_called()

    def test_incomplete_call_does_not_trigger_plain_fallback(self):
        with mock.patch.object(agent, 'STREAM', True), \
             mock.patch.object(agent, '_stream_chat', side_effect=agent.IncompleteToolCall('synthetic')), \
             mock.patch.object(agent, '_call_model_plain') as plain:
            with self.assertRaises(agent.IncompleteToolCall):
                agent.call_model('http://127.0.0.1:1/v1', 'fake', [])
            plain.assert_not_called()


if __name__ == '__main__':
    unittest.main()
