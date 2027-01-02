"""Tests for install_antigravity.py. Run from the repo root: python3 -m unittest discover -s scripts"""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import install_antigravity


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.home = Path(self.tmp.name) / "home & co"
        self.skill = self.root / "plugins/demo/skills/demo"
        self.write(self.skill / "SKILL.md", 'run "${CLAUDE_SKILL_DIR}/scripts/a.py"\n')
        self.write(self.skill / "scripts/a.py", "one\n")
        self.write(self.skill / "scripts/__pycache__/a.pyc", "junk\n")
        self.write(self.root / "plugins/demo/antigravity/agents/rev.md", "agent\n")
        self.dest = self.home / ".gemini/config/skills/demo"
        self.backups = self.home / ".local/state/skillknot/backups"

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def go(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = install_antigravity.main(list(args), self.root, self.home)
        return code, out.getvalue()

    def installed(self):
        return {
            p.relative_to(self.dest).as_posix()
            for p in self.dest.rglob("*")
            if p.is_file()
        }

    def test_first_install_fills_in_the_skill_folder(self):
        code, out = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(self.installed(), {"SKILL.md", "scripts/a.py"})
        self.assertEqual(
            (self.dest / "SKILL.md").read_text(), f'run "{self.dest}/scripts/a.py"\n'
        )
        self.assertTrue((self.home / ".gemini/config/agents/rev.md").is_file())
        self.assertEqual(out.count("added:"), 2)

    def test_update_replaces_the_whole_skill_and_keeps_the_old_copy(self):
        self.go()
        self.write(self.dest / "SKILL.md", "my own edit\n")
        (self.skill / "scripts/a.py").unlink()
        self.write(self.skill / "scripts/b.py", "two\n")
        code, out = self.go()
        self.assertEqual(code, 0)
        self.assertIn(f"updated: {self.dest}", out)
        self.assertEqual(self.installed(), {"SKILL.md", "scripts/b.py"})
        kept = list(self.backups.glob("*/skills/demo"))
        self.assertEqual(len(kept), 1)
        self.assertEqual((kept[0] / "SKILL.md").read_text(), "my own edit\n")
        self.assertEqual((kept[0] / "scripts/a.py").read_text(), "one\n")

    def test_second_run_changes_nothing(self):
        self.go()
        code, out = self.go("--force")
        self.assertEqual((code, out.count("unchanged:")), (0, 2))
        self.assertEqual(list(self.backups.glob("*/skills")), [])

    def test_two_updates_in_one_second_keep_both_copies(self):
        for text in ("one", "two", "three"):
            self.write(self.skill / "scripts/a.py", text)
            self.go()
        self.assertEqual(len(list(self.backups.glob("*/skills/demo"))), 2)

    def test_a_linked_folder_is_left_alone(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.symlink_to(self.skill)
        code, out = self.go()
        self.assertEqual(code, 1)
        self.assertIn("skipped:", out)
        self.assertTrue(self.dest.is_symlink())
        self.assertIn("${CLAUDE_SKILL_DIR}", (self.skill / "SKILL.md").read_text())

    def test_plugin_bundle_installs_into_plugins_dir_with_paths_filled_in(self):
        bundle = self.root / "plugins/bundled"
        self.write(
            bundle / "antigravity/plugin.json",
            '{"name": "bundled", "description": "demo"}\n',
        )
        self.write(
            bundle / "antigravity/mcp_config.json",
            '{"mcpServers": {"bundled": {"command": "python3", "args": ["${ANTIGRAVITY_PLUGIN_DIR}/skills/bundled/scripts/srv.py"]}}}\n',
        )
        self.write(
            bundle / "skills/bundled/SKILL.md",
            'cli "${CLAUDE_SKILL_DIR}/scripts/ctl.py"\n',
        )
        self.write(bundle / "skills/bundled/scripts/srv.py", "mcp\n")
        self.write(bundle / "skills/bundled/scripts/ctl.py", "ctl\n")

        code, _ = self.go()
        self.assertEqual(code, 0)
        pdest = self.home / ".gemini/config/plugins/bundled"
        self.assertFalse((self.home / ".gemini/config/skills/bundled").exists())
        self.assertTrue((pdest / "plugin.json").is_file())
        self.assertIn(
            f"{pdest}/skills/bundled/scripts/srv.py",
            (pdest / "mcp_config.json").read_text(),
        )
        self.assertEqual(
            (pdest / "skills/bundled/SKILL.md").read_text(),
            f'cli "{pdest}/skills/bundled/scripts/ctl.py"\n',
        )


if __name__ == "__main__":
    unittest.main()
