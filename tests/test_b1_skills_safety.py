"""Existing skills are user data; initial provisioning must never replace them."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent


class SkillSafetyTests(unittest.TestCase):
    def test_existing_custom_and_old_skills_and_notes_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            old = root / 'run_command' / 'SKILL.md'
            old.parent.mkdir(parents=True)
            old.write_text('<!-- версия навыка: 1. -->\nuser edits', encoding='utf-8')
            notes = old.parent / 'MY_NOTES.md'
            notes.write_text('private notes', encoding='utf-8')
            custom = root / 'read_image' / 'SKILL.md'
            custom.parent.mkdir()
            custom.write_text('custom with no version', encoding='utf-8')
            with mock.patch.object(agent, 'SKILLS_DIR', root):
                agent.ensure_skill_files()
                agent.ensure_skill_files()
            self.assertIn('user edits', old.read_text(encoding='utf-8'))
            self.assertEqual(notes.read_text(encoding='utf-8'), 'private notes')
            self.assertEqual(custom.read_text(encoding='utf-8'), 'custom with no version')
            self.assertTrue((root / 'web_search' / 'SKILL.md').is_file())

    def test_skill_directory_symlink_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'; root.mkdir()
            outside = Path(tmp) / 'outside'; outside.mkdir()
            try:
                (root / 'run_command').symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest('symlinks unavailable')
            with mock.patch.object(agent, 'SKILLS_DIR', root):
                agent.ensure_skill_files()
            self.assertEqual(list(outside.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
