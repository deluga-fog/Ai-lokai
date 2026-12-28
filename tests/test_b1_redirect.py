"""Local providers must not forward model requests to redirect targets."""
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
import agent


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.hits.append(self.path)
        self.send_response(302)
        self.send_header('Location', '/redirect-target')
        self.end_headers()
    def log_message(self, *args):
        pass


class LocalRedirectTests(unittest.TestCase):
    def test_local_request_rejects_redirect_in_cli_and_web(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.hits = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f'http://127.0.0.1:{server.server_address[1]}/models'
            with self.assertRaises(urllib.error.HTTPError):
                agent._open_model_url(urllib.request.Request(url), 2)
            with mock.patch.object(agent, 'WEB_MODE', True), mock.patch.object(agent, 'WEB_CANCEL_EVENT', threading.Event()):
                with self.assertRaises(urllib.error.HTTPError):
                    agent._open_url_with_cancel(urllib.request.Request(url), 2, agent._Cancel())
            self.assertEqual(server.hits, ['/models', '/models'])
        finally:
            server.shutdown(); server.server_close(); thread.join(3)
