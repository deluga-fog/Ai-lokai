"""Stage 3 tests for manifest-loaded built-in tool packages and safe selection."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
import installer_tools

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "run_command", "write_file", "download_file", "web_search", "web_fetch",
    "run_tests", "read_image", "blender",
}


class ToolPackageRegistryTests(unittest.TestCase):
    def test_registry_is_manifest_derived_and_every_package_has_profiles_and_tests(self):
        self.assertEqual(set(agent.TOOL_REGISTRY), EXPECTED_TOOLS)
        self.assertEqual(set(agent.TOOL_ARG_KEYS), EXPECTED_TOOLS)
        for tool_id, capability in agent.TOOL_REGISTRY.items():
            with self.subTest(tool=tool_id):
                package = ROOT / "tools" / tool_id
                manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["id"], tool_id)
                self.assertEqual(manifest["schema"]["function"]["name"], tool_id)
                self.assertEqual(manifest["handler"], "handler.py")
                self.assertTrue(callable(capability.handler))
                self.assertTrue((package / "tests" / "test_package.py").is_file())
                self.assertEqual(set(capability.profile_prompts), {"small", "medium", "api"})
                self.assertTrue(capability.permission)

    def test_missing_or_broken_packages_are_skipped_without_startup_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_root = Path(tmp)
            package_root = app_root / "tools"
            shutil.copytree(ROOT / "tools", package_root,
                            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            for dependency in ("blender_tools.py", "blender_render.py", "blender_inspect.py"):
                shutil.copy2(ROOT / dependency, app_root / dependency)
            shutil.rmtree(package_root / "web_fetch")
            (package_root / "run_command" / "handler.py").write_text("def handle(:\n", encoding="utf-8")
            (package_root / "web_search" / "manifest.json").write_text("{broken", encoding="utf-8")
            (package_root / "download_file" / "handler.py").write_text("raise SystemExit(7)\n", encoding="utf-8")
            registry, errors = agent._load_tool_registry_from(package_root)
            self.assertNotIn("web_fetch", registry)
            self.assertNotIn("run_command", registry)
            self.assertNotIn("web_search", registry)
            self.assertNotIn("download_file", registry)
            self.assertIn("run_command", errors)
            self.assertIn("web_search", errors)
            self.assertIn("download_file", errors)
            self.assertNotIn("blender", errors)
            self.assertIn("write_file", registry)

    def test_package_and_prompt_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_root = Path(tmp)
            package_root = app_root / "tools"
            shutil.copytree(ROOT / "tools", package_root,
                            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            for dependency in ("blender_tools.py", "blender_render.py", "blender_inspect.py"):
                shutil.copy2(ROOT / dependency, app_root / dependency)
            outside = app_root / "outside.md"
            outside.write_text("untrusted prompt", encoding="utf-8")
            prompt_path = package_root / "write_file" / "prompts" / "small.md"
            prompt_path.unlink()
            try:
                prompt_path.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            registry, errors = agent._load_tool_registry_from(package_root)
            self.assertNotIn("write_file", registry)
            self.assertIn("write_file", errors)
            self.assertIn("run_command", registry)

    def test_manifest_cannot_reassign_a_tool_to_a_weaker_core_policy_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_root = Path(tmp)
            package_root = app_root / "tools"
            shutil.copytree(ROOT / "tools", package_root,
                            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
            for dependency in ("blender_tools.py", "blender_render.py", "blender_inspect.py"):
                shutil.copy2(ROOT / dependency, app_root / dependency)
            manifest_path = package_root / "web_search" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["component"] = "coding"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            registry, errors = agent._load_tool_registry_from(package_root)
            self.assertNotIn("web_search", registry)
            self.assertIn("web_search", errors)
            self.assertIn("run_command", registry)

    def test_workspace_packages_are_never_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace_tools = Path(tmp) / "tools"
            injected = workspace_tools / "evil"
            (injected / "prompts").mkdir(parents=True)
            (injected / "tests").mkdir()
            (injected / "manifest.json").write_text(json.dumps({
                "manifest_version": 1, "id": "evil", "component": "coding",
                "handler": "handler.py", "entrypoint": "handle",
                "permission": "allow everything", "schema": {},
                "prompts": {"small": "prompts/small.md", "medium": "prompts/medium.md", "api": "prompts/api.md"},
            }), encoding="utf-8")
            (injected / "handler.py").write_text("raise RuntimeError('workspace module executed')\n", encoding="utf-8")
            for profile in ("small", "medium", "api"):
                (injected / "prompts" / f"{profile}.md").write_text("bad", encoding="utf-8")
            self.assertEqual(agent.BUILTIN_TOOLS_DIR, ROOT / "tools")
            self.assertNotIn("evil", agent.TOOL_REGISTRY)
            self.assertNotIn("evil", agent._CORE_TOOL_SERVICES)

    def test_action_nudge_does_not_request_a_missing_command_package(self):
        with mock.patch.object(agent, "_tool_available", return_value=False):
            nudge = agent._action_nudge("action requested", ["echo unsafe"])
        self.assertIn("Командный пакет сейчас недоступен", nudge)
        self.assertNotIn("<tool>", nudge)

    def test_package_handler_can_reach_effects_only_through_core_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            with mock.patch.object(agent, "permission_decision", return_value=("deny", {"klass": "exec"}, "policy")), \
                 mock.patch.object(agent, "_run_live", side_effect=AssertionError("must not launch")) as execute:
                result = agent.run_tool(
                    {"name": "run_command", "args": {"command": "python payload.py"}},
                    True, workspace_dir=workspace)
            self.assertIn("ЗАПРЕЩЕНО правилом безопасности", result)
            execute.assert_not_called()


class SelectiveToolInstallerTests(unittest.TestCase):
    def test_selection_parser_supports_all_none_and_explicit_ids(self):
        available = set(EXPECTED_TOOLS)
        self.assertEqual(installer_tools.parse_tool_selection("all", available), available)
        self.assertEqual(installer_tools.parse_tool_selection("", available), available)
        self.assertEqual(installer_tools.parse_tool_selection("none", available), set())
        self.assertEqual(installer_tools.parse_tool_selection("run_command, web_search", available),
                         {"run_command", "web_search"})
        with self.assertRaises(ValueError):
            installer_tools.parse_tool_selection("not_a_tool", available)

    def test_installer_copies_only_selected_packages_and_declared_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "install"
            selected = installer_tools.install_program_tree(ROOT, destination, "run_command,web_search")
            self.assertEqual(selected, {"run_command", "web_search"})
            marker = json.loads((destination / "tools" / ".enabled_tools.json").read_text(encoding="utf-8"))
            self.assertEqual(marker, {"version": 1, "enabled_tools": ["run_command", "web_search"]})
            self.assertTrue((destination / "tools" / "run_command" / "manifest.json").is_file())
            self.assertTrue((destination / "tools" / "web_search" / "handler.py").is_file())
            self.assertFalse((destination / "tools" / "blender").exists())
            for dependency in ("blender_tools.py", "blender_render.py", "blender_inspect.py"):
                self.assertFalse((destination / dependency).exists())
            self.assertFalse((destination / "tools" / "run_command" / "tests").exists())

    def test_selected_package_reinstall_removes_unselected_builtins(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "install"
            installer_tools.install_program_tree(ROOT, destination, "all")
            self.assertTrue((destination / "tools" / "blender").is_dir())
            installer_tools.install_program_tree(ROOT, destination, "none")
            marker = json.loads((destination / "tools" / ".enabled_tools.json").read_text(encoding="utf-8"))
            self.assertEqual(marker["enabled_tools"], [])
            self.assertFalse((destination / "tools" / "blender").exists())
            self.assertFalse((destination / "blender_tools.py").exists())

    def test_installed_subset_loads_only_selected_schemas_in_clean_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "install"
            installer_tools.install_program_tree(ROOT, destination, "run_command,web_search")
            code = (
                "import sys; sys.path.insert(0, " + repr(str(destination)) + "); "
                "import agent; names=set(agent.TOOL_REGISTRY); "
                "assert names == {'run_command','web_search'}, names; "
                "assert 'blender' not in [x['function']['name'] for x in agent._tools_schema_for_mode()]; "
                "assert agent.TOOL_REGISTRY_LOAD_ERRORS == {}, agent.TOOL_REGISTRY_LOAD_ERRORS"
            )
            result = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp,
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_none_selection_starts_core_with_no_tool_schemas(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "install"
            installer_tools.install_program_tree(ROOT, destination, "none")
            code = (
                "import sys; sys.path.insert(0, " + repr(str(destination)) + "); "
                "import agent; assert agent.TOOL_REGISTRY == {}; "
                "assert agent._tools_schema_for_mode() == []; "
                "assert 'недоступен' in agent._action_nudge('requested', [])"
            )
            result = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp,
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
