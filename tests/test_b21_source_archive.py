"""Verify the shipped B2.1 source archive, not imports from the repository tree."""
from __future__ import annotations

import ast
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = ROOT / 'windows_app' / 'tests' / 'build_b21_source.py'
SPEC = importlib.util.spec_from_file_location('b21_source_builder_test', BUILDER_PATH)
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


class B21SourceArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='b21-source-archive-')
        self.temp_root = Path(self.tmp.name)
        archive_override = os.environ.get('B21_BUILD_ARCHIVE')
        self.archive_path = Path(archive_override).resolve() if archive_override else self.temp_root / 'B21_BUILD_SOURCE.zip'
        self.extracted = self.temp_root / 'clean-extract'
        self.extracted.mkdir()
        if not archive_override:
            BUILDER.build_archive(self.archive_path)
        with ZipFile(self.archive_path) as archive:
            archive.extractall(self.extracted)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _module_path(root: Path, module: str) -> Path | None:
        path = root.joinpath(*module.split('.'))
        if path.with_suffix('.py').is_file():
            return path.with_suffix('.py')
        init = path / '__init__.py'
        return init if init.is_file() else None

    def test_static_runtime_dependency_closure_and_optional_pyinstaller_imports(self):
        with ZipFile(self.archive_path) as archive:
            shipped = set(archive.namelist())
        required = {
            'docs/guides/B21_BUILD_RU.md', 'docs/reports/B2_1_STATUS_RU.md',
            'desktop_exe.py', 'desktop_data.py', 'desktop_modules.py', 'arena_ledger.py',
            'b2_launch.py', 'web_app.py',
            'windows_app/build/build_windows.ps1', 'windows_app/build/requirements.txt',
            'windows_app/backend/arena_provider.py', 'windows_app/backend/credential_store.py',
            'windows_app/tests/verify_fix4_011.py',
            'agent.py', 'runtime_paths.py', 'project_policy.py', 'arena_security.py',
            'agent_modules/__init__.py', 'agent_modules/loader.py', 'agent_modules/terminal_ui.py',
            'agent_modules/permissions.py', 'agent_modules/command_execution.py', 'agent_modules/tools.py',
            'agent_modules/web_tools.py', 'agent_modules/model_client.py', 'agent_modules/prompts.py',
            'agent_modules/agent_loop.py', 'agent_modules/tool_calls.py', 'agent_modules/tools_registry.py',
            'prompts/small.md', 'prompts/medium.md', 'prompts/api.md',
            'tools/run_command/manifest.json', 'tools/run_command/handler.py',
            'tools/write_file/manifest.json', 'tools/download_file/manifest.json',
            'tools/web_search/manifest.json', 'tools/web_fetch/manifest.json',
            'tools/run_tests/manifest.json', 'tools/read_image/manifest.json',
            'tools/blender/manifest.json', 'tools/blender/handler.py',
            'workspace_ops.py', 'workspace_metrics.py', 'pick_model.py',
            'blender_tools.py', 'blender_render.py', 'blender_inspect.py',
            'desktop_telemetry.py', 'windows_gpu_counters.py',
            'windows_app/backend/__init__.py', 'windows_app/backend/adapter.py',
            'windows_app/backend/model_lifecycle.py', 'windows_app/backend/blender_lifecycle.py',
            'windows_app/backend/optional_dictionary.py',
            'windows_app/frontend/index.html',
            'windows_app/frontend/app.js', 'windows_app/frontend/i18n.js',
            'windows_app/frontend/services/desktop-live.js',
            'windows_app/frontend/styles/main-live.css', 'windows_app/frontend/styles/dictionary.css',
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
            '2_START_AGENT.bat', '3_ONE_CLICK_ALL.bat', '4_START_ARENA.bat', 'START_AI.bat',
            'one_click.py', 'arena_launch.py', 'launcher_common.py', 'web_ui.html',
            'web/static/app.js', 'web/static/app.css',
            'windows_app/frontend/live.html', 'windows_app/frontend/live.js', 'windows_app/frontend/live.css',
        }
        self.assertTrue(retired.isdisjoint(shipped), sorted(retired & shipped))
        self.assertFalse(any(name.startswith('web/') for name in shipped))

        roots = (
            'desktop_exe', 'b2_launch', 'web_app', 'agent', 'pick_model',
            'desktop_modules', 'arena_ledger', 'desktop_telemetry', 'windows_gpu_counters',
            'windows_app.backend.adapter', 'windows_app.backend.arena_provider',
            'windows_app.backend.credential_store', 'windows_app.backend.model_lifecycle',
            'windows_app.backend.blender_lifecycle', 'windows_app.backend.optional_dictionary',
            'blender_tools',
        )
        pending = list(roots)
        visited = set()
        missing = set()
        while pending:
            module = pending.pop()
            if module in visited:
                continue
            visited.add(module)
            source = self._module_path(ROOT, module)
            if source is None:
                continue
            rel = source.relative_to(ROOT).as_posix()
            if rel not in shipped:
                missing.add(rel)
                continue
            tree = ast.parse(source.read_text(encoding='utf-8'), filename=rel)
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules.append(node.module)
                for imported in modules:
                    if self._module_path(ROOT, imported) is not None:
                        pending.append(imported)
        self.assertFalse(missing, f'Project-local imports omitted from archive: {sorted(missing)}')

        build_script = (ROOT / 'windows_app/build/build_windows.ps1').read_text(encoding='utf-8')
        self.assertIn('--add-data "$(Join-Path $root \'tools\');tools"', build_script)
        for module in BUILDER.PYINSTALLER_HIDDEN_IMPORTS:
            self.assertIn(f'--hidden-import {module}', build_script)
        requirements = (ROOT / 'windows_app/build/requirements.txt').read_text(encoding='utf-8').lower()
        self.assertIn('psutil==', requirements)
        self.assertIn('nvidia-ml-py==', requirements)  # ships the optional `pynvml` runtime module
        self.assertTrue({'blender_tools.py', 'blender_render.py', 'blender_inspect.py'} <= shipped)
        build_script = (ROOT / 'windows_app/build/build_windows.ps1').read_text(encoding='utf-8')
        for name in ('blender_tools.py', 'blender_render.py', 'blender_inspect.py'):
            self.assertIn(f"(Join-Path $root '{name}');.", build_script)
        self.assertFalse(any(name.lower().endswith(('.exe', '.gguf')) for name in shipped))
        self.assertFalse(any('/models/' in ('/' + name.lower()) for name in shipped))

    def test_imports_catalog_and_real_planner_from_clean_extraction(self):
        data = self.temp_root / 'isolated-data'
        existing_models = self.temp_root / 'existing-models'
        existing_models.mkdir()
        model_bytes = b'GGUF' + (3).to_bytes(4, 'little') + b'isolated synthetic header only'
        model_path = existing_models / 'existing-Q4.gguf'
        model_path.write_bytes(model_bytes)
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
sys.path.insert(0, str(root))
modules = ('desktop_exe', 'desktop_data', 'b2_launch', 'web_app', 'agent', 'runtime_paths',
           'project_policy', 'arena_security', 'workspace_ops', 'workspace_metrics',
           'pick_model', 'desktop_telemetry', 'windows_gpu_counters',
           'windows_app.backend.adapter', 'windows_app.backend.model_lifecycle',
           'windows_app.backend.blender_lifecycle', 'windows_app.backend.optional_dictionary', 'blender_tools')
loaded = {name: importlib.import_module(name) for name in modules}
for module in loaded.values():
    origin = getattr(module, '__file__', None)
    if origin:
        assert Path(origin).resolve().is_relative_to(root), (origin, root)
agent = loaded['agent']
picker = loaded['pick_model']
assert agent.PROMPT_PROFILES_DIR.resolve() == root / 'prompts'
assert agent.select_prompt_profile('http://127.0.0.1:5001/v1', 'Qwen3-4B.gguf') == 'small'
assert agent._blender_component_present() is True  # integration scripts ship; the Blender binary remains external
assert not any(root.rglob('*.exe')) and not any(root.rglob('*.gguf'))
from web_app import WebManager
from windows_app.backend.adapter import BackendAdapter
manager = WebManager()
try:
    adapter = BackendAdapter(manager)
    assert adapter.state()['ok']
    assert adapter.capabilities()['ok']
    assert adapter.skills()['ok']
    assert adapter.projects()['ok']
    dictionary_status = adapter.dictionary_status()
    assert dictionary_status['ok'] and dictionary_status['dictionary']['installed'] is False
    assert dictionary_status['dictionary']['enabled'] is False
    assert dictionary_status['dictionary']['lookup_network'] is False
    session_id = adapter.state()['state']['session_id']
    blender_status = adapter.blender_status(session_id)
    assert blender_status['ok'] and blender_status['blender']['component_available'], blender_status
    assert blender_status['blender']['executable_exists'] is False
    assert blender_status['blender']['version_probe_performed'] is False
    assert adapter.workspace_files(session_id)['ok']
    selected = adapter.set_local_models_directory(str(model_dir))
finally:
    manager.close()
assert selected['ok'], selected
catalog = adapter.local_models()
assert catalog['ok'] and catalog['directory_exists'], catalog
assert catalog['models_directory'] == str(model_dir)
assert [row['name'] for row in catalog['models']] == ['existing-Q4.gguf']
picker.vram_free_gb = lambda: None
picker.ram_available_gb = lambda: None
estimate = adapter.plan_local_model('existing-Q4.gguf', 4096)
assert estimate['ok'], estimate
assert estimate['context_tokens'] == 4096
assert estimate['plan']['scope'] == 'read_only_host_memory_estimate'
assert estimate['plan']['vram_measured'] is False
assert model_dir.joinpath('existing-Q4.gguf').read_bytes() == b'GGUF' + (3).to_bytes(4, 'little') + b'isolated synthetic header only'

# The optional telemetry providers can be absent; core imports still succeed.
class BlockOptionalImports:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'psutil', 'pynvml'}:
            raise ModuleNotFoundError(fullname)
sys.meta_path.insert(0, BlockOptionalImports())
from desktop_telemetry import ResourceSampler
sampler = ResourceSampler.optional()
assert sampler.psutil is None and sampler.nvml is None
sampler.close()
print(json.dumps({'imports': len(loaded), 'catalog': catalog['models'][0]['name'],
                  'plan_scope': estimate['plan']['scope'], 'optional_telemetry': 'graceful'}))
'''
        # -I ignores PYTHONPATH and the current working directory. Only the
        # extracted payload is inserted explicitly into this clean child process.
        env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP', 'HOME')
               if key in os.environ}
        result = subprocess.run(
            [sys.executable, '-I', '-c', script, str(self.extracted), str(data), str(existing_models)],
            cwd=self.temp_root, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
        self.assertIn('read_only_host_memory_estimate', result.stdout)


if __name__ == '__main__':
    unittest.main()
