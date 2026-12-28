"""Prompt profile selection, capability filtering, and parser-valid examples."""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent


ROOT = Path(__file__).resolve().parents[1]
LOCAL_API = "http://127.0.0.1:5001/v1"
REMOTE_API = "https://api.example.invalid/v1"


class PromptProfileTests(unittest.TestCase):
    def test_profiles_are_bundled_templates_with_dynamic_tool_sections(self):
        self.assertEqual(set(agent.PROMPT_PROFILE_IDS), {"small", "medium", "api"})
        for profile in agent.PROMPT_PROFILE_IDS:
            with self.subTest(profile=profile):
                path = ROOT / "prompts" / f"{profile}.md"
                self.assertTrue(path.is_file())
                text = path.read_text(encoding="utf-8")
                self.assertIn("{{AVAILABLE_TOOLS}}", text)
                self.assertIn("{{TOOL_EXAMPLE}}", text)
                self.assertIn("{{WORKSPACE_DIR}}", text)
                for tool_id in agent.TOOL_REGISTRY:
                    self.assertNotIn(tool_id, text, f"{profile} hardcodes a tool outside its availability gate")

    def test_auto_selection_uses_provider_then_local_model_size_and_manual_override(self):
        self.assertEqual(agent.select_prompt_profile(LOCAL_API, "Qwen3VL-4B-Instruct-Q4_K_M.gguf"), "small")
        self.assertEqual(agent.select_prompt_profile(LOCAL_API, "Qwen3-8B-Instruct-Q4_K_M.gguf"), "medium")
        self.assertEqual(agent.select_prompt_profile(LOCAL_API, "Mistral-7B-Instruct.gguf"), "medium")
        self.assertEqual(agent.select_prompt_profile(LOCAL_API, "unknown-local.gguf"), "medium")
        self.assertEqual(agent.select_prompt_profile(REMOTE_API, "Qwen3-4B.gguf"), "api")
        self.assertEqual(agent.select_prompt_profile(REMOTE_API, "Qwen3-4B.gguf", "small"), "small")
        self.assertEqual(agent.select_prompt_profile(LOCAL_API, "Qwen3-70B.gguf", "api"), "api")

    def test_local_gguf_file_size_is_a_safe_fallback_for_unknown_model_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            models = Path(tmp)
            (models / "compact.gguf").write_bytes(b"x")
            large = models / "large.gguf"
            large.write_bytes(b"xxxx")
            with mock.patch.object(agent, "MODELS_DIR", models), \
                 mock.patch.object(agent, "SMALL_MODEL_FILE_LIMIT_BYTES", 3):
                self.assertEqual(agent.select_prompt_profile(LOCAL_API, "compact.gguf"), "small")
                self.assertEqual(agent.select_prompt_profile(LOCAL_API, "large.gguf"), "medium")
                self.assertIsNone(agent._local_model_file_size(str(large)))
                self.assertIsNone(agent._local_model_file_size("../large.gguf"))

    def test_each_profile_example_parses_and_names_an_available_tool(self):
        available = {item["function"]["name"] for item in agent._tools_schema_for_mode()}
        for profile in agent.PROMPT_PROFILE_IDS:
            with self.subTest(profile=profile):
                prompt = agent.system_prompt_for_workspace(
                    Path("/tmp"), base_url=LOCAL_API, model="Qwen3-8B.gguf", prompt_profile=profile)
                examples = re.findall(r"<tool>\{.*?</tool>", prompt, flags=re.DOTALL)
                self.assertEqual(len(examples), 1)
                call = agent.parse_tool_call(examples[0])
                self.assertIn(call["name"], available)
                self.assertIsInstance(call.get("args"), dict)

    def test_prompt_lists_only_tools_allowed_by_current_session(self):
        with agent.session_tool_scope({"disabled_components": ["coding"]}):
            prompt = agent.system_prompt_for_workspace(Path("/tmp"), base_url=LOCAL_API, model="local-model")
            for name in ("run_command", "write_file", "run_tests"):
                self.assertNotIn(name, prompt)
            self.assertIn("web_search", prompt)
            examples = re.findall(r"<tool>\{.*?</tool>", prompt, flags=re.DOTALL)
            self.assertEqual(len(examples), 1)
            available = {item["function"]["name"] for item in agent._tools_schema_for_mode()}
            self.assertIn(agent.parse_tool_call(examples[0])["name"], available)

    def test_manual_profile_status_is_validated_and_describes_automatic_choice(self):
        status = agent.prompt_profile_status(REMOTE_API, "Qwen3-4B.gguf", "bogus")
        self.assertEqual(status["configured"], "auto")
        self.assertEqual(status["provider"], "api")
        self.assertEqual(status["active"], "api")
        self.assertEqual(status["selection_reason"], "remote_provider")
        manual = agent.prompt_profile_status(REMOTE_API, "Qwen3-4B.gguf", "small")
        self.assertEqual(manual["configured"], "small")
        self.assertEqual(manual["active"], "small")
        self.assertEqual(manual["selection_reason"], "manual_override")


if __name__ == "__main__":
    unittest.main()
