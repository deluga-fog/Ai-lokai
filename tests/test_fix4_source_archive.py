"""Verify the distinct Fix4 source snapshot from a clean extraction."""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import stat
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = ROOT / "windows_app" / "tests" / "build_fix4_source.py"
SPEC = importlib.util.spec_from_file_location("fix4_source_builder_test", BUILDER_PATH)
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class Fix4SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fix4-source-archive-")
        self.temp_root = Path(self.tmp.name)
        archive_override = os.environ.get("FIX4_BUILD_ARCHIVE")
        self.archive_path = Path(archive_override).resolve() if archive_override else self.temp_root / "FIX4_BUILD_SOURCE.zip"
        self.extracted = self.temp_root / "clean-extract"
        self.extracted.mkdir()
        if not archive_override:
            BUILDER.build_archive(self.archive_path)
        with ZipFile(self.archive_path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise AssertionError("ZIP paths must be unique")
            for info in archive.infolist():
                member = Path(info.filename)
                mode = (info.external_attr >> 16) & 0xFFFF
                if member.is_absolute() or ".." in member.parts or stat.S_ISLNK(mode):
                    raise AssertionError(f"Unsafe ZIP member: {info.filename}")
            bad_member = archive.testzip()
            if bad_member:
                raise AssertionError(f"Corrupt ZIP member: {bad_member}")
            archive.extractall(self.extracted)
        sidecar = self.archive_path.with_name(self.archive_path.name + ".sha256").read_text(encoding="ascii")
        actual = hashlib.sha256(self.archive_path.read_bytes()).hexdigest()
        self.assertEqual(sidecar, f"{actual}  {self.archive_path.name}\n")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _module_path(root: Path, module: str) -> Path | None:
        path = root.joinpath(*module.split("."))
        if path.with_suffix(".py").is_file():
            return path.with_suffix(".py")
        init = path / "__init__.py"
        return init if init.is_file() else None

    def test_fix4_manifest_build_closure_and_artifact_exclusions(self):
        with ZipFile(self.archive_path) as archive:
            names = archive.namelist()
            shipped = set(names)
            self.assertEqual(len(names), len(shipped), "archive paths must be unique")
            self.assertIsNone(archive.testzip())
            for name in names:
                path = Path(name)
                self.assertFalse(path.is_absolute(), name)
                self.assertNotIn("..", path.parts, name)
                self.assertNotIn(".git", path.parts, name)
                self.assertNotIn("__pycache__", path.parts, name)
                self.assertFalse(BUILDER._is_excluded(path), name)
                self.assertNotIn(path.suffix.lower(), BUILDER.EXCLUDED_SUFFIXES, name)
            required = {
                "docs/reports/FIX4_BUILD_RU.md", "FIX4_SOURCE_MANIFEST.json", "desktop_exe.py", "desktop_data.py",
                "desktop_modules.py", "arena_ledger.py", "b2_launch.py", "web_app.py",
                "agent.py", "arena_security.py", "project_policy.py", "runtime_paths.py",
                "agent_modules/__init__.py", "agent_modules/loader.py", "agent_modules/terminal_ui.py",
                "agent_modules/permissions.py", "agent_modules/command_execution.py", "agent_modules/tools.py",
                "agent_modules/web_tools.py", "agent_modules/model_client.py", "agent_modules/prompts.py",
                "agent_modules/agent_loop.py", "agent_modules/tool_calls.py", "agent_modules/tools_registry.py",
                "prompts/small.md", "prompts/medium.md", "prompts/api.md",
                "tools/run_command/manifest.json", "tools/run_command/handler.py",
                "tools/write_file/manifest.json", "tools/download_file/manifest.json",
                "tools/web_search/manifest.json", "tools/web_fetch/manifest.json",
                "tools/run_tests/manifest.json", "tools/read_image/manifest.json",
                "tools/blender/manifest.json", "tools/blender/handler.py",
                "pick_model.py", "workspace_ops.py", "workspace_metrics.py",
                "blender_tools.py", "blender_render.py", "blender_inspect.py", "LICENSE",
                "windows_app/build/build_windows.ps1", "windows_app/build/requirements.txt",
                "windows_app/backend/arena_provider.py", "windows_app/backend/credential_store.py",
                "windows_app/backend/optional_dictionary.py", "windows_app/backend/blender_lifecycle.py",
                "windows_app/frontend/index.html", "windows_app/frontend/app.js",
                "windows_app/frontend/i18n.js",
                "windows_app/frontend/services/desktop-live.js", "windows_app/frontend/services/activity.mjs",
                "windows_app/frontend/styles/main-live.css", "windows_app/frontend/styles/dictionary.css",
                "windows_app/tests/verify_fix4_011.py",
            }
            self.assertTrue(required <= shipped, sorted(required - shipped))
            for tool_id in ("run_command", "write_file", "download_file", "web_search",
                            "web_fetch", "run_tests", "read_image", "blender"):
                package_files = {f"tools/{tool_id}/manifest.json", f"tools/{tool_id}/handler.py",
                                 f"tools/{tool_id}/tests/test_package.py"}
                package_files.update(f"tools/{tool_id}/prompts/{profile}.md"
                                     for profile in ("small", "medium", "api"))
                with self.subTest(tool_package=tool_id):
                    self.assertTrue(package_files <= shipped, sorted(package_files - shipped))
            retired = {
                "2_START_AGENT.bat", "3_ONE_CLICK_ALL.bat", "4_START_ARENA.bat", "START_AI.bat",
                "one_click.py", "arena_launch.py", "launcher_common.py", "web_ui.html",
                "web/static/app.js", "web/static/app.css",
                "windows_app/frontend/live.html", "windows_app/frontend/live.js", "windows_app/frontend/live.css",
                "gen_anime.bat", "gen_anime_chain_fixed.bat", "gen_anime_img2img.bat",
                "gen_anime_sequence.bat", "yolo_autolabel.py", "yolo_autolabel.bat",
                "skills/images/SKILL.md",
            }
            self.assertTrue(retired.isdisjoint(shipped), sorted(retired & shipped))
            self.assertFalse(any(name.startswith("web/") for name in shipped))
            self.assertFalse(any(name.endswith((".exe", ".dll", ".gguf", ".safetensors", ".sqlite", ".db"))
                                 for name in names))
            self.assertNotIn("FIX4_REQUIREMENTS/Fix4-Resume.zip.json", shipped)
            self.assertNotIn("B21_BUILD_SOURCE.zip", shipped)

            manifest = json.loads(archive.read(BUILDER.MANIFEST_NAME))
            self.assertEqual(manifest["archive_kind"], "AI-lokai Desktop Fix4 source snapshot")
            self.assertEqual(manifest["build_label"], 4)
            entries = {row["path"]: row for row in manifest["files"]}
            self.assertEqual(set(entries) | {BUILDER.MANIFEST_NAME}, shipped)
            for name, entry in entries.items():
                payload = archive.read(name)
                self.assertEqual(entry["size"], len(payload), name)
                self.assertEqual(entry["sha256"], hashlib.sha256(payload).hexdigest(), name)

        roots = (
            "desktop_exe", "b2_launch", "web_app", "agent", "pick_model", "desktop_modules",
            "arena_ledger", "desktop_telemetry", "windows_gpu_counters",
            "windows_app.backend.adapter", "windows_app.backend.arena_provider",
            "windows_app.backend.credential_store", "windows_app.backend.model_lifecycle",
            "windows_app.backend.blender_lifecycle", "windows_app.backend.optional_dictionary",
            "blender_tools",
        )
        pending, visited, missing = list(roots), set(), set()
        while pending:
            module = pending.pop()
            if module in visited:
                continue
            visited.add(module)
            source = self._module_path(ROOT, module)
            if source is None:
                continue
            relative = source.relative_to(ROOT).as_posix()
            if relative not in shipped:
                missing.add(relative)
                continue
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=relative)
            for node in ast.walk(tree):
                imported = []
                if isinstance(node, ast.Import):
                    imported.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    imported.append(node.module)
                for name in imported:
                    if self._module_path(ROOT, name) is not None:
                        pending.append(name)
        self.assertFalse(missing, f"Project-local imports omitted: {sorted(missing)}")

        build_script = (ROOT / "windows_app" / "build" / "build_windows.ps1").read_text(encoding="utf-8")
        for module in BUILDER.PYINSTALLER_HIDDEN_IMPORTS:
            self.assertIn(f"--hidden-import {module}", build_script)
        self.assertIn("--add-data \"$(Join-Path $root 'prompts');prompts\"", build_script)
        self.assertIn("--add-data \"$(Join-Path $root 'tools');tools\"", build_script)
        requirements = (ROOT / "windows_app" / "build" / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertIn("pyinstaller==", requirements)
        self.assertIn("pywebview==", requirements)
        self.assertIn("psutil==", requirements)
        self.assertIn("nvidia-ml-py==", requirements)
        for name in ("blender_tools.py", "blender_render.py", "blender_inspect.py"):
            self.assertIn(f"(Join-Path $root '{name}');.", build_script)
        live_index = (ROOT / "windows_app" / "frontend" / "index.html").read_text(encoding="utf-8")
        for icon_id in ("i-paperclip", "i-thinking-brain", "i-terminal", "i-file-view"):
            self.assertIn(f'id="{icon_id}"', live_index)

    def test_imports_and_smokes_runtime_from_clean_extraction(self):
        data = self.temp_root / "isolated-data"
        models = self.temp_root / "existing-models"
        models.mkdir()
        model_bytes = b"GGUF" + (3).to_bytes(4, "little") + b"isolated synthetic header only"
        (models / "existing-Q4.gguf").write_bytes(model_bytes)
        script = r'''
import importlib, json, os, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
data = Path(sys.argv[2]).resolve()
model_dir = Path(sys.argv[3]).resolve()
assert os.environ.get('PYTHONPATH') is None
assert not any('/home/user/Ai-lokai' in str(entry) for entry in sys.path)
os.environ['AI_DATA_DIR'] = str(data)
os.environ['AI_CHAT_DIR'] = str(data / 'chats')
os.environ['AGENT_WORKSPACE_DIR'] = str(data / 'workspaces')
os.environ['AI_PERMISSIONS'] = str(data / 'permissions.json')
os.environ['AI_DESKTOP_B1'] = '1'
os.environ['AI_RESOURCE_MONITOR'] = '0'
os.environ['AI_WEB_PORT'] = '0'
os.environ['AI_WEB_EXACT_PORT'] = '1'
sys.path.insert(0, str(root))
modules = ('desktop_exe', 'desktop_data', 'b2_launch', 'web_app', 'agent', 'runtime_paths',
           'project_policy', 'arena_security', 'workspace_ops', 'workspace_metrics', 'pick_model',
           'desktop_modules', 'arena_ledger', 'desktop_telemetry',
           'windows_gpu_counters', 'windows_app.backend.adapter', 'windows_app.backend.model_lifecycle',
           'windows_app.backend.blender_lifecycle', 'windows_app.backend.optional_dictionary',
           'windows_app.backend.arena_provider', 'windows_app.backend.credential_store', 'blender_tools')
loaded = {name: importlib.import_module(name) for name in modules}
for module in loaded.values():
    origin = getattr(module, '__file__', None)
    if origin:
        assert Path(origin).resolve().is_relative_to(root), (origin, root)
agent = loaded['agent']
assert agent.PROMPT_PROFILES_DIR.resolve() == root / 'prompts'
assert agent.select_prompt_profile('http://127.0.0.1:5001/v1', 'Qwen3-4B.gguf') == 'small'
assert agent._blender_component_present() is True
assert not any(root.rglob('*.exe')) and not any(root.rglob('*.gguf'))
from web_app import WebManager
from windows_app.backend.adapter import BackendAdapter
from urllib.request import Request, build_opener, ProxyHandler
import threading
manager = WebManager()
server = loaded['web_app']._create_server(manager)
server_thread = threading.Thread(target=server.serve_forever, daemon=True)
server_thread.start()
try:
    adapter = BackendAdapter(manager)
    assert adapter.state()['ok']
    assert adapter.capabilities()['ok']
    assert adapter.skills()['ok']
    assert adapter.projects()['ok']
    dictionary = adapter.dictionary_status()['dictionary']
    assert dictionary['installed'] is False and dictionary['enabled'] is False
    assert dictionary['lookup_network'] is False and dictionary['lookup_uses_llm'] is False
    session_id = adapter.state()['state']['session_id']
    blender = adapter.blender_status(session_id)['blender']
    assert blender['component_available'] and not blender['executable_exists']
    assert not blender['version_probe_performed']
    assert adapter.set_local_models_directory(str(model_dir))['ok']
    catalog = adapter.local_models()
    opener = build_opener(ProxyHandler({}))
    base_url = 'http://127.0.0.1:' + str(server.server_port)
    with opener.open(base_url + '/desktop/', timeout=5) as response:
        html = response.read().decode('utf-8')
        assert response.status == 200 and 'app.js' in html
    with opener.open(base_url + '/desktop/app.js', timeout=5) as response:
        assert response.status == 200 and b'applySettings' in response.read()
    request = Request(base_url + '/api/b1', data=json.dumps({'action':'state'}).encode('utf-8'),
                      headers={'Content-Type':'application/json', 'X-CSRF-Token':server.csrf_token,
                               'Origin':base_url}, method='POST')
    with opener.open(request, timeout=5) as response:
        api_state = json.loads(response.read())
        assert response.status == 200 and api_state['ok']
finally:
    server.shutdown()
    server_thread.join(timeout=5)
    server.server_close()
    manager.close()
assert catalog['ok'] and catalog['directory_exists']
assert catalog['models_directory'] == str(model_dir)
assert [row['name'] for row in catalog['models']] == ['existing-Q4.gguf']
assert model_dir.joinpath('existing-Q4.gguf').read_bytes() == b'GGUF' + (3).to_bytes(4, 'little') + b'isolated synthetic header only'
print(json.dumps({'imports':len(loaded),'catalog':catalog['models'][0]['name'],
                  'dictionary':'off by default','blender':'external/not probed'}))
'''
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME") if key in os.environ}
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(self.extracted), str(data), str(models)],
            cwd=self.temp_root, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn('"dictionary": "off by default"', result.stdout)
        self.assertIn('"blender": "external/not probed"', result.stdout)


if __name__ == "__main__":
    unittest.main()
