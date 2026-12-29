"""Contract tests for the built-in blender package."""
import importlib.util
import json
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]


class ToolPackageTests(unittest.TestCase):
    def test_manifest_handler_and_profile_prompts(self):
        manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "blender")
        self.assertEqual(manifest["schema"]["function"]["name"], "blender")
        handler_path = PACKAGE / manifest["handler"]
        spec = importlib.util.spec_from_file_location("test_handler_blender", handler_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        calls = []
        class Context:
            def execute(self, args):
                calls.append(args)
                return "core-result"
        args = manifest["prompt_example"]
        self.assertEqual(module.handle(Context(), args), "core-result")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], args)
        for profile in ("small", "medium", "api"):
            prompt_path = PACKAGE / manifest["prompts"][profile]
            self.assertTrue(prompt_path.is_file(), profile)
            prompt = prompt_path.read_text(encoding="utf-8").strip()
            self.assertTrue(prompt, profile)
            self.assertIn("ShaderNodeBsdfPrincipled", prompt, profile)
            self.assertIn("точный путь", prompt, profile)


if __name__ == "__main__":
    unittest.main()
