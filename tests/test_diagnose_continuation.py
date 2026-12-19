import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('diagnose_continuation', Path(__file__).with_name('diagnose_continuation.py'))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


class Response:
    def __init__(self, body, content_type):
        self.body = io.BytesIO(body)
        self.status = 200
        self.headers = {'Content-Type': content_type}
    def __enter__(self): return self
    def __exit__(self, *args): self.body.close()
    def __iter__(self): return iter(self.body)
    def read(self, *args): return self.body.read(*args)


class DiagnosticTests(unittest.TestCase):
    def test_local_urls_only(self):
        self.assertEqual(d.endpoint('http://127.0.0.1:5001/'), 'http://127.0.0.1:5001')
        for url in ('http://example.org', 'http://localhost.example.org', 'http://user@localhost:5001', 'file:///tmp/x'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                d.endpoint(url)

    def test_plain_request_limit_and_reasoning(self):
        def fake(req, timeout):
            payload = json.loads(req.data)
            self.assertEqual(payload['max_tokens'], 32)
            self.assertFalse(payload['stream'])
            self.assertNotIn('tools', payload)
            body = {'choices': [{'finish_reason': 'length', 'message': {'content': '', 'reasoning_content': 'partial'}}],
                    'usage': {'prompt_tokens': 99, 'completion_tokens': 32}}
            return Response(json.dumps(body).encode(), 'application/json')
        with patch.object(d.urllib.request, 'urlopen', side_effect=fake):
            result = d.request_chat('http://localhost:5001', d.initial_messages('test'), False)
        self.assertEqual(result['reasoning'], 'partial')
        self.assertEqual(result['prompt_tokens'], 99)
        self.assertEqual(d.check_length(result)[0], 'PASS')

    def test_stream_collects_finish_reason_usage_and_incomplete_stream(self):
        events = [
            {'choices': [{'delta': {'reasoning_content': 'a'}, 'finish_reason': None}]},
            {'choices': [{'delta': {'content': 'b'}, 'finish_reason': 'length'}]},
            {'choices': [], 'usage': {'prompt_tokens': 12, 'completion_tokens': 32}},
        ]
        def response(done):
            body = b''.join(('data: ' + json.dumps(e) + '\n\n').encode() for e in events)
            return Response(body + (b'data: [DONE]\n\n' if done else b''), 'text/event-stream')
        with patch.object(d.urllib.request, 'urlopen', return_value=response(True)):
            result = d.request_chat('http://localhost:5001', d.initial_messages('test'), True)
        self.assertEqual((result['content'], result['reasoning'], result['finish_reason']), ('b', 'a', 'length'))
        self.assertEqual(result['prompt_tokens'], 12)
        with patch.object(d.urllib.request, 'urlopen', return_value=response(False)):
            result = d.request_chat('http://localhost:5001', d.initial_messages('test'), True)
        self.assertEqual(d.check_length(result)[0], 'INCONCLUSIVE')

    def test_syntax_check_never_executes(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / 'marker'
            source = f"open({str(marker)!r}, 'w').write('danger')"
            self.assertEqual(d.check_syntax(source), 'valid')
            self.assertFalse(marker.exists())
        self.assertEqual(d.check_syntax('def x('), 'invalid_or_incomplete')

    def test_no_overwrite_report_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'report.json'
            path.write_text('keep', encoding='utf-8')
            with patch.object(d, 'get_json', side_effect=OSError('unavailable')):
                result = d.main(['--output', str(path)])
            self.assertEqual(result, 1)
            self.assertEqual(path.read_text(encoding='utf-8'), 'keep')


if __name__ == '__main__': unittest.main()
