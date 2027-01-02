"""Tests for the handoff handoff_check.py helper script.

Run from the repo root: python3 -m unittest discover -s scripts
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HELPER_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "handoff"
    / "skills"
    / "handoff"
    / "scripts"
)
sys.path.insert(0, str(HELPER_DIR))
import handoff_check


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        shell=False,
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Test User")
    _git(path, "config", "user.email", "noreply@example.com")
    (path / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")


def _write_jsonl(path: Path, records: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(rec) for rec in records) + "\n", encoding="utf-8"
    )


class HandoffCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = handoff_check.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_clean_and_dirty_repo_and_no_home_paths(self):
        repo = self.root / "demo-repo"
        _init_repo(repo)

        rc_clean, out_clean, err_clean = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc_clean, 0)
        self.assertEqual(err_clean, "")
        self.assertNotIn("/Users/", out_clean)
        self.assertNotIn("/home/", out_clean)
        clean_data = json.loads(out_clean)
        self.assertFalse(clean_data["needs_save"])
        self.assertEqual(len(clean_data["repos"]), 1)
        r0 = clean_data["repos"][0]
        self.assertEqual(r0["name"], "demo-repo")
        self.assertEqual(r0["branch"], "main")
        self.assertEqual(r0["dirty_count"], 0)
        self.assertEqual(r0["modified_files"], [])
        self.assertEqual(r0["untracked_files"], [])
        self.assertEqual(r0["stash_count"], 0)

        # Make repo dirty: modified file, stashed change, untracked file
        (repo / "README.md").write_text("# Stash me\n", encoding="utf-8")
        _git(repo, "stash", "push", "-m", "wip")
        (repo / "README.md").write_text("# Dirty\n", encoding="utf-8")
        (repo / "notes.md").write_text("untracked\n", encoding="utf-8")

        rc_dirty, out_dirty, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc_dirty, 0)
        self.assertNotIn("/Users/", out_dirty)
        self.assertNotIn("/home/", out_dirty)
        dirty_data = json.loads(out_dirty)
        self.assertTrue(dirty_data["needs_save"])
        rd = dirty_data["repos"][0]
        self.assertEqual(rd["dirty_count"], 2)
        self.assertEqual(rd["modified_files"], ["README.md"])
        self.assertEqual(rd["untracked_files"], ["notes.md"])
        self.assertEqual(rd["stash_count"], 1)

        rc_txt, out_txt, _ = self._run_cli(["--repo", str(repo)])
        self.assertEqual(rc_txt, 0)
        self.assertNotIn("/Users/", out_txt)
        self.assertIn("=== SCRIPT REPORT ===", out_txt)
        self.assertIn("Needs save: yes", out_txt)

        rc_q, out_q, _ = self._run_cli(["--repo", str(repo), "--quiet"])
        self.assertEqual(rc_q, 0)
        self.assertNotIn("=== SCRIPT REPORT ===", out_q)
        self.assertIn("Repo: demo-repo [main]", out_q)

    def test_missing_worktree_and_security_rejections(self):
        repo = self.root / "repo"
        _init_repo(repo)
        missing_wt = self.root / "repo-wt-gone"

        rc, out, err = self._run_cli(
            ["--repo", str(repo), "--worktree", str(missing_wt), "--json"]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertIsNotNone(data["worktree"])
        self.assertFalse(data["worktree"]["exists"])
        self.assertEqual(data["worktree"]["name"], "repo-wt-gone")
        self.assertFalse(data["needs_save"])

        # Traversal rejected on --repo and --worktree
        rc_tr, _, err_tr = self._run_cli(
            ["--repo", str(repo / ".." / "repo"), "--quiet"]
        )
        self.assertEqual(rc_tr, 1)
        self.assertIn("traversal", err_tr.lower())

        rc_wt_tr, _, err_wt_tr = self._run_cli(
            [
                "--repo",
                str(repo),
                "--worktree",
                str(self.root / ".." / "wt"),
                "--quiet",
            ]
        )
        self.assertEqual(rc_wt_tr, 1)
        self.assertIn("traversal", err_wt_tr.lower())

        # Symlink rejected on --repo and --worktree (even dangling)
        sym_repo = self.root / "sym-repo"
        sym_repo.symlink_to(repo)
        rc_sr, _, err_sr = self._run_cli(["--repo", str(sym_repo), "--quiet"])
        self.assertEqual(rc_sr, 1)
        self.assertIn("symlink", err_sr.lower())

        dangling_wt = self.root / "dangling-wt"
        dangling_wt.symlink_to(self.root / "nonexistent-target")
        rc_sw, _, err_sw = self._run_cli(
            ["--repo", str(repo), "--worktree", str(dangling_wt), "--quiet"]
        )
        self.assertEqual(rc_sw, 1)
        self.assertIn("symlink", err_sw.lower())

    def test_throwaway_candidates_inbound_reference_detection(self):
        repo = self.root / "throwaway-repo"
        _init_repo(repo)
        (repo / "README.md").write_text(
            "Evidence saved in keep_test.tmp for review.\n", encoding="utf-8"
        )
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-m", "reference keep_test.tmp")

        (repo / "test_throwaway.tmp").write_text("temp\n", encoding="utf-8")
        (repo / "keep_test.tmp").write_text("cited\n", encoding="utf-8")

        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        by_path = {
            item["path"]: item["referenced_by_tracked"]
            for item in data["throwaway_candidates"]
        }
        self.assertEqual(
            by_path,
            {
                "keep_test.tmp": True,
                "test_throwaway.tmp": False,
            },
        )

    def test_session_stats_integration_and_missing_transcript_fallback(self):
        repo = self.root / "stats-repo"
        _init_repo(repo)
        brain = self.root / "brain"
        conv_id = "11111111-1111-1111-1111-111111111111"
        scratch_dir = brain / conv_id / "scratch"
        scratch_dir.mkdir(parents=True, exist_ok=True)
        (scratch_dir / "draft.md").write_text("hello\n", encoding="utf-8")

        transcript = brain / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        _write_jsonl(
            transcript,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Finish the task.",
                },
                {
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": "2027-01-02T09:00:05Z",
                    "model": "model-fast-v1",
                    "input_tokens": 5_000,
                    "cache_read_tokens": 150_000,
                    "output_tokens": 200,
                    "tool_calls": [
                        {
                            "name": "write_file",
                            "args": {"Path": "src/a.py", "Overwrite": True},
                        },
                        {
                            "name": "write_file",
                            "args": {"Path": "src/b.py", "Overwrite": True},
                        },
                        {
                            "name": "write_file",
                            "args": {"Path": "src/c.py", "Overwrite": True},
                        },
                    ],
                },
            ],
        )

        rc, out, err = self._run_cli(
            [
                "--repo",
                str(repo),
                "--conversation-id",
                conv_id,
                "--brain-dir",
                str(brain),
                "--json",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertNotIn("/Users/", out)
        data = json.loads(out)
        self.assertEqual(data["scratch_files"], ["draft.md"])
        stats = data["session_stats"]
        self.assertIsNotNone(stats)
        self.assertIn("main", stats)
        self.assertIn("subagents", stats)
        self.assertEqual(len(stats["user_actions"]), 1)
        self.assertIn("Context reached 155K (>=150K ceiling)", stats["user_actions"][0])
        self.assertEqual(len(stats["agent_diagnostics"]), 2)
        diag_text = "\n".join(stats["agent_diagnostics"])
        self.assertIn("Main thread reached 155K peak context", diag_text)
        self.assertIn("3 non-scratch write_file rewrites", diag_text)

        # Missing transcript fails gracefully without breaking git check
        missing_conv = "22222222-2222-2222-2222-222222222222"
        rc_m, out_m, _ = self._run_cli(
            [
                "--repo",
                str(repo),
                "--conversation-id",
                missing_conv,
                "--brain-dir",
                str(brain),
                "--json",
            ]
        )
        self.assertEqual(rc_m, 0)
        data_m = json.loads(out_m)
        self.assertIsNone(data_m["session_stats"])
        self.assertIsNotNone(data_m["stats_error"])
        self.assertEqual(len(data_m["repos"]), 1)


if __name__ == "__main__":
    unittest.main()
