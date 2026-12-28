import io
import json
import os
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import Request

import agent


class _ModelStubHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "local-test-model"}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class AgentLoopbackProxyTests(unittest.TestCase):
    def test_model_requests_bypass_system_proxy_in_cli_and_web_modes(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _ModelStubHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = Request(f"http://127.0.0.1:{server.server_port}/v1/models")
            proxy_env = {
                "HTTP_PROXY": "http://127.0.0.1:1",
                "http_proxy": "http://127.0.0.1:1",
                "ALL_PROXY": "http://127.0.0.1:1",
                "all_proxy": "http://127.0.0.1:1",
                "NO_PROXY": "",
                "no_proxy": "",
            }
            with patch.dict(os.environ, proxy_env), \
                 patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()):
                for web_mode in (False, True):
                    with self.subTest(web_mode=web_mode), patch.object(agent, "WEB_MODE", web_mode):
                        result = agent._open_model_json(request, timeout=2)
                        self.assertEqual(result["data"][0]["id"], "local-test-model")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_503_does_not_retry_or_expose_server_body(self):
        def unavailable(req, _timeout):
            raise urllib.error.HTTPError(
                req.full_url, 503, "Service Unavailable", {},
                io.BytesIO(b'{"error":"proxy or endpoint unavailable"}'),
            )

        with (
            patch.object(agent, "WEB_MODE", False),
            patch.object(agent, "NATIVE_TOOLS", True),
            patch.object(agent, "NATIVE_TOOLS_OK", True),
            patch.object(agent, "_open_model_json", side_effect=unavailable) as request,
            patch.object(agent.time, "sleep"),
        ):
            with self.assertRaises(agent.ModelError) as caught:
                agent._call_model_plain(
                    "http://127.0.0.1:5001/v1", "test-model",
                    [{"role": "user", "content": "hello"}],
                )
            self.assertNotIn("proxy or endpoint unavailable", str(caught.exception))
            self.assertIn("повтор отключён", str(caught.exception))
            self.assertTrue(agent.NATIVE_TOOLS_OK)
            self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
