# -*- coding: utf-8 -*-
"""Регрессионные тесты на обходы классификатора разрешений (P0).

1. cmd.exe не считает одинарные кавычки кавычками: `echo 'x & del file'` в cmd.exe
   исполняет три команды, поэтому проверка разрешений обязана видеть `del`.
2. certutil может скачивать файлы и менять хранилище сертификатов — нельзя считать
   его командой чтения; без вопроса разрешён только `-hashfile`.
3. `2>&1` — перенаправление дескриптора, а не отдельная команда `1`.
4. Ранний 403 с непрочитанным телом POST закрывает keep-alive соединение.
"""
import http.client
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import agent
import web_app


EMPTY_POLICY = {"allow": [], "ask": [], "deny": []}


class CmdQuotingSplitTests(unittest.TestCase):
    def test_cmd_exe_does_not_treat_single_quotes_as_quotes(self):
        command = "echo 'x & del important.txt & echo '"
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=True):
            parts = agent._split_subcommands(command)
            analysis = agent.analyze_command(command, "/tmp/ws")
        self.assertEqual([p.strip() for p in parts],
                         ["echo 'x", "del important.txt", "echo '"])
        self.assertEqual([p[1] for p in analysis["parts"]], ["echo", "del", "echo"])
        self.assertEqual(analysis["parts"][1][2], "delete")
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=True), \
             mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            verdict, why_analysis, _ = agent.permission_decision(command, "/tmp/ws")
        self.assertEqual(verdict, "ask")
        self.assertEqual(why_analysis["klass"], "delete")

    def test_posix_sh_keeps_single_quotes_protecting_operators(self):
        # В sh одинарные кавычки — настоящие кавычки, `&` внутри них не разделитель.
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=False):
            parts = agent._split_subcommands("echo 'x & del important.txt'")
        self.assertEqual(parts, ["echo 'x & del important.txt'"])

    def test_cmd_exe_caret_escapes_operator(self):
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=True):
            parts = agent._split_subcommands("ls ^& del a.txt")
        self.assertEqual(parts, ["ls ^& del a.txt"])

    def test_cmd_exe_double_quotes_still_protect_operators(self):
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=True):
            parts = agent._split_subcommands('echo "a & b" & dir')
        self.assertEqual(parts, ['echo "a & b"', "dir"])

    def test_posix_backslash_escapes_operator(self):
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=False):
            parts = agent._split_subcommands(r"echo a\&b")
        self.assertEqual(parts, [r"echo a\&b"])

    def test_posix_backslash_inside_double_quotes_keeps_quote(self):
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=False):
            parts = agent._split_subcommands(r'echo "say \"hi\" & more"')
        self.assertEqual(parts, [r'echo "say \"hi\" & more"'])


class RedirectAndCertutilTests(unittest.TestCase):
    def test_dupstderr_redirect_is_not_a_separate_command(self):
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            analysis = agent.analyze_command("ls 2>&1", "/tmp/ws")
            verdict, why, _ = agent.permission_decision("ls 2>&1", "/tmp/ws")
        self.assertEqual([p[1] for p in analysis["parts"]], ["ls"])
        self.assertEqual(analysis["klass"], "read")
        self.assertNotIn("1", " ".join(analysis["external_write_reasons"]))
        self.assertEqual(verdict, "allow")

    def test_windows_redirect_to_file_keeps_dupstderr_with_target(self):
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            analysis = agent.analyze_command("dir > listing.txt 2>&1", "/tmp/ws")
            verdict, why, _ = agent.permission_decision("dir > listing.txt 2>&1", "/tmp/ws")
        self.assertEqual([p[1] for p in analysis["parts"]], ["dir"])
        self.assertEqual(analysis["klass"], "write")
        self.assertEqual(verdict, "ask")
        self.assertNotIn("у 1 возможны", why)

    def test_posix_ampersand_redirect_writes_file(self):
        with mock.patch.object(agent, "_cmd_exe_quoting", return_value=False), \
             mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            analysis = agent.analyze_command("ls &> out.txt", "/tmp/ws")
        self.assertEqual(analysis["klass"], "write")

    def test_certutil_download_and_store_changes_require_confirmation(self):
        commands = [
            "certutil -urlcache -split -f https://example.com/a.exe a.exe",
            "certutil -f -decode payload.b64 payload.exe",
            "certutil -importpfx evil.pfx",
            "certutil -addstore -f TrustedPublisher evil.cer",
            "certutil -delstore -user My somecert",
        ]
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            for command in commands:
                with self.subTest(command=command):
                    analysis = agent.analyze_command(command, "/tmp/ws")
                    verdict, _, _ = agent.permission_decision(command, "/tmp/ws")
                    self.assertEqual(analysis["parts"][0][2], "exec")
                    self.assertEqual(verdict, "ask")
                    self.assertTrue(analysis["external_write_requires_once"])

    def test_certutil_hashfile_stays_read_only(self):
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            analysis = agent.analyze_command("certutil -hashfile agent.py SHA256", "/tmp/ws")
            verdict, _, _ = agent.permission_decision("certutil -hashfile agent.py SHA256", "/tmp/ws")
        self.assertEqual(analysis["parts"][0][2], "read")
        self.assertEqual(verdict, "allow")

    def test_class_exec_deny_covers_certutil_non_hash_modes(self):
        policy = {"allow": [], "ask": [], "deny": ["class:exec"]}
        with mock.patch.object(agent, "_load_policy", return_value=policy):
            denied, _, _ = agent.permission_decision(
                "certutil -urlcache -f https://example.com/a.exe a.exe", "/tmp/ws")
            allowed, _, _ = agent.permission_decision("certutil -hashfile a.txt SHA256", "/tmp/ws")
        self.assertEqual(denied, "deny")
        self.assertEqual(allowed, "allow")


class _MinimalManager:
    """Минимальный менеджер для HTTP-тестов: нужны только атрибуты и /api/new."""

    def __init__(self):
        self.hub = web_app.EventHub()
        self.closed = False
        self.shutdown_requested = False

    def new_session(self):
        return {"ok": True}


class EarlyRejectionKeepAliveTests(unittest.TestCase):
    def setUp(self):
        self.server = web_app.LocalHTTPServer(("127.0.0.1", 0), web_app.RequestHandler)
        self.server.manager = _MinimalManager()
        self.server.csrf_token = "test-csrf-token"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def _raw_post_with_body(self, headers: dict) -> http.client.HTTPResponse:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        body = json.dumps({"text": "x" * 500}).encode("utf-8")
        connection.request("POST", "/api/new", body=body, headers={
            "Content-Type": "application/json",
            "Origin": f"http://127.0.0.1:{self.port}",
            **headers,
        })
        response = connection.getresponse()
        response.read()
        return connection, response

    def test_bad_csrf_with_body_closes_connection(self):
        connection, response = self._raw_post_with_body({"X-CSRF-Token": "wrong"})
        try:
            self.assertEqual(response.status, 403)
            self.assertEqual((response.getheader("Connection") or "").lower(), "close")
            # http.client помечает такое соединение как не переиспользуемое
            self.assertTrue(response.will_close)
        finally:
            connection.close()

    def test_bad_csrf_does_not_reuse_socket_for_pipelined_request(self):
        # Два запроса подряд по одному TCP-соединению: после 403 сервер закрывает
        # соединение и не должен разбирать остаток первого тела как второй запрос.
        body = json.dumps({"text": "x" * 200}).encode("utf-8")
        raw = (
            b"POST /api/new HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            + f"Origin: http://127.0.0.1:{self.port}\r\n".encode()
            + b"X-CSRF-Token: wrong\r\nContent-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode() + body
            + b"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as sock:
            sock.sendall(raw)
            chunks = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
        reply = b"".join(chunks)
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1, reply[:200])
        self.assertIn(b"403", reply.split(b"\r\n", 1)[0])

    def test_bad_host_with_body_closes_connection(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.putrequest("POST", "/api/new", skip_host=True)
        connection.putheader("Host", "evil.example")
        connection.putheader("X-CSRF-Token", "test-csrf-token")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", "10")
        connection.endheaders()
        connection.send(b"0123456789")
        response = connection.getresponse()
        response.read()
        try:
            self.assertEqual(response.status, 403)
            self.assertEqual((response.getheader("Connection") or "").lower(), "close")
        finally:
            connection.close()

    def test_event_stream_announces_connection_close(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request("GET", "/api/events", headers={
                "Origin": f"http://127.0.0.1:{self.port}",
            })
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual((response.getheader("Connection") or "").lower(), "close")
            self.server.manager.closed = True
            self.server.manager.hub.publish({"type": "ping"})
            body = response.read()  # завершается по закрытию соединения
            self.assertIn(b": connected", body)
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
