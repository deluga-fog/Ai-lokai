"""Offline and lifecycle tests for the explicitly installed data-only dictionary."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from windows_app.backend import optional_dictionary as dictionary


FIXTURE_README = "# Test dictionary\n\n## Dictionary\n\n" + "".join(
    f"* **term{i}**\n  - термин{i}\n" for i in range(40)
) + """
* **thread pool**
  - группа потоков
  - пул потоков
* **copy and paste**
  - копирование и вставка
"""
FIXTURE_LICENSE = b"MIT License\\nFixture license for tests only.\\n"
FIXTURE_SHA_README = hashlib.sha256(FIXTURE_README.encode("utf-8")).hexdigest()
FIXTURE_SHA_LICENSE = hashlib.sha256(FIXTURE_LICENSE).hexdigest()


@contextmanager
def fake_upstream():
    def fetch(filename: str) -> bytes:
        if filename == "README.md":
            return FIXTURE_README.encode("utf-8")
        if filename == "LICENSE":
            return FIXTURE_LICENSE
        raise AssertionError(f"unexpected upstream path: {filename}")

    with ExitStack() as stack:
        stack.enter_context(patch.object(dictionary, "UPSTREAM_README_SHA256", FIXTURE_SHA_README))
        stack.enter_context(patch.object(dictionary, "UPSTREAM_LICENSE_SHA256", FIXTURE_SHA_LICENSE))
        stack.enter_context(patch.object(dictionary, "_github_contents", side_effect=fetch))
        yield


class OptionalDictionaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="optional-dictionary-")
        self.data = Path(self.temp.name) / "app-data"
        self.manager = dictionary.OptionalDictionaryManager(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_nothing_is_downloaded_or_enabled_by_default(self):
        self.assertEqual(self.manager.status()["reason"], "not_installed")
        with patch.object(dictionary, "_github_contents", side_effect=AssertionError("network must not run")) as fetch:
            with self.assertRaises(ValueError):
                self.manager.install()
            fetch.assert_not_called()
        self.assertFalse((self.data / "modules").exists())
        with self.assertRaises(RuntimeError):
            self.manager.lookup("thread")

    def test_pinned_github_contents_validate_commit_path_and_sha256(self):
        fixtures = {'README.md':FIXTURE_README.encode('utf-8'), 'LICENSE':FIXTURE_LICENSE}
        expected_hashes = {'README.md':FIXTURE_SHA_README, 'LICENSE':FIXTURE_SHA_LICENSE}
        with patch.object(dictionary, 'UPSTREAM_README_SHA256', FIXTURE_SHA_README), \
             patch.object(dictionary, 'UPSTREAM_LICENSE_SHA256', FIXTURE_SHA_LICENSE):
            for filename, contents in fixtures.items():
                url = f'{dictionary.API_ROOT}/{filename}?ref={dictionary.UPSTREAM_COMMIT}'
                payload = json.dumps({'path':filename,'encoding':'base64',
                                      'content':base64.b64encode(contents).decode('ascii')}).encode('utf-8')
                response = MagicMock()
                response.__enter__.return_value = response
                response.status = 200
                response.geturl.return_value = url
                response.read.return_value = payload
                with patch.object(dictionary.urllib.request, 'urlopen', return_value=response) as open_url:
                    self.assertEqual(dictionary._github_contents(filename), contents)
                request = open_url.call_args.args[0]
                self.assertEqual(request.full_url, url)
                self.assertEqual(open_url.call_args.kwargs['timeout'], 20)
                self.assertEqual(hashlib.sha256(contents).hexdigest(), expected_hashes[filename])

            tampered = MagicMock()
            tampered.__enter__.return_value = tampered
            tampered.status = 200
            tampered.geturl.return_value = f'{dictionary.API_ROOT}/README.md?ref={dictionary.UPSTREAM_COMMIT}'
            tampered.read.return_value = json.dumps({'path':'README.md','encoding':'base64',
                'content':base64.b64encode(fixtures['README.md'] + b' changed').decode('ascii')}).encode('utf-8')
            with patch.object(dictionary, 'UPSTREAM_README_SHA256', '0' * 64), \
                 patch.object(dictionary.urllib.request, 'urlopen', return_value=tampered):
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    dictionary._github_contents('README.md')

    def test_explicit_install_is_disabled_until_enabled_then_lookup_is_offline(self):
        with fake_upstream():
            installed = self.manager.install(confirmed=True)
            self.assertTrue(installed["installed"])
            self.assertFalse(installed["enabled"])
            self.assertGreaterEqual(installed["entry_count"], 40)
            with self.assertRaises(RuntimeError):
                self.manager.lookup("threadPool")
            self.manager.set_enabled(True)
            with patch.object(dictionary, "_github_contents", side_effect=AssertionError("lookup must be offline")) as fetch:
                camel = self.manager.lookup("threadPool")
                snake = self.manager.lookup("thread_pool")
                phrase = self.manager.lookup("please use thread pool here")
                first_party = self.manager.lookup("copy_path")
                fetch.assert_not_called()
        self.assertTrue(camel["exact"])
        self.assertEqual(camel["matches"][0]["translations"], ["группа потоков", "пул потоков"])
        self.assertTrue(snake["exact"])
        self.assertFalse(phrase["exact"])
        self.assertEqual(phrase["matches"][0]["term"], "thread pool")
        self.assertTrue(first_party["exact"])
        for result in (camel, snake, phrase, first_party):
            self.assertTrue(result["offline"])
            self.assertFalse(result["network_used"])
            self.assertFalse(result["llm_used"])
            self.assertFalse(result["chat_written"])

    def test_lookup_uses_the_same_verified_dictionary_bytes_without_reopening_path(self):
        with fake_upstream():
            self.manager.install(confirmed=True)
            self.manager.set_enabled(True)
            original_read = self.manager._read_installed
            dictionary_file = self.manager.module_dir / "dictionary.json"

            def replace_after_validation():
                verified = original_read()
                dictionary_file.write_text(json.dumps({"thread pool": ["OUTSIDE-SENTINEL"]}), encoding="utf-8")
                return verified

            with patch.object(self.manager, "_read_installed", side_effect=replace_after_validation):
                result = self.manager.lookup("thread pool")
        self.assertIn("группа потоков", result["copy_text"])
        self.assertNotIn("OUTSIDE-SENTINEL", result["copy_text"])

    def test_disable_uninstall_and_restore_touch_only_module_files(self):
        chat = self.data / "chats" / "session-1" / "chat.json"
        workspace = self.data / "workspaces" / "session-1" / "user.txt"
        chat.parent.mkdir(parents=True)
        workspace.parent.mkdir(parents=True)
        chat.write_text("history", encoding="utf-8")
        workspace.write_text("user data", encoding="utf-8")
        with fake_upstream():
            self.manager.install(confirmed=True)
            self.manager.set_enabled(True)
            disabled = self.manager.set_enabled(False)
            self.assertFalse(disabled["enabled"])
            with self.assertRaises(RuntimeError):
                self.manager.lookup("thread")
            module_file = self.manager.module_dir / "dictionary.json"
            module_file.write_text("{}", encoding="utf-8")
            self.assertFalse(self.manager.status()["installed"])
            restored = self.manager.install(confirmed=True, restore=True)
            self.assertTrue(restored["installed"])
            self.assertFalse(restored["enabled"])
            self.manager.uninstall(confirmed=True)
        self.assertFalse(self.manager.module_dir.exists())
        self.assertEqual(chat.read_text(encoding="utf-8"), "history")
        self.assertEqual(workspace.read_text(encoding="utf-8"), "user data")

    def test_unknown_files_and_reparse_points_are_never_deleted_or_followed(self):
        with fake_upstream():
            self.manager.install(confirmed=True)
            unknown = self.manager.module_dir / "keep-me.txt"
            unknown.write_text("not managed", encoding="utf-8")
            with self.assertRaises(OSError):
                self.manager.uninstall(confirmed=True)
            self.assertEqual(unknown.read_text(encoding="utf-8"), "not managed")
            with self.assertRaises(OSError):
                self.manager.install(confirmed=True, restore=True)
            self.assertEqual(unknown.read_text(encoding="utf-8"), "not managed")

        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        sentinel = outside / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        modules = self.data / "modules"
        if hasattr(Path, "symlink_to"):
            try:
                modules.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("directory symlinks are unavailable in this environment")
        else:
            self.skipTest("directory symlinks are unavailable in this environment")
        unsafe = dictionary.OptionalDictionaryManager(self.data)
        self.assertEqual(unsafe.status()["reason"], "unsafe_path")
        with self.assertRaises(OSError):
            unsafe.install(confirmed=True)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_query_limits_and_non_english_input_are_rejected(self):
        with fake_upstream():
            self.manager.install(confirmed=True)
            self.manager.set_enabled(True)
            with self.assertRaises(ValueError):
                self.manager.lookup("слово")
            with self.assertRaises(ValueError):
                self.manager.lookup("x" * 241)


if __name__ == "__main__":
    unittest.main()
