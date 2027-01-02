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
from unittest import mock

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


def _init_repo(path: Path, *, with_remote: bool = True) -> Path | None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Test User")
    _git(path, "config", "user.email", "noreply@example.com")
    (path / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")
    if not with_remote:
        return None
    origin = path.parent / f"{path.name}-origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(origin)],
        shell=False,
        capture_output=True,
        text=True,
        check=True,
    )
    _git(path, "remote", "add", "origin", str(origin))
    _git(path, "push", "-u", "origin", "main")
    return origin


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

        # Missing transcript fails gracefully without breaking git check or leaking paths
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
        self.assertNotIn("/Users/", out_m)
        self.assertNotIn("/home/", out_m)
        self.assertNotIn(str(self.root), out_m)
        data_m = json.loads(out_m)
        self.assertIsNone(data_m["session_stats"])
        self.assertIsNotNone(data_m["stats_error"])
        self.assertNotIn("/Users/", data_m["stats_error"])
        self.assertNotIn("/home/", data_m["stats_error"])
        self.assertNotIn(str(self.root), data_m["stats_error"])
        self.assertEqual(len(data_m["repos"]), 1)

    def test_unpushed_branches_detached_pruned_no_remote_and_stash(self):
        # 1. Clean branch from origin/main without upstream -> ahead=0, needs_save=False
        repo = self.root / "branch-repo"
        origin = _init_repo(repo, with_remote=True)
        assert origin is not None
        _git(repo, "checkout", "--no-track", "-b", "clean-no-up", "origin/main")
        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], 0)
        self.assertEqual(data["repos"][0]["behind"], "unknown")
        self.assertFalse(data["needs_save"])

        # 2. New unpushed branch (no upstream, remote exists, 1 commit ahead)
        (repo / "feature.txt").write_text("work\n", encoding="utf-8")
        _git(repo, "add", "feature.txt")
        _git(repo, "commit", "-m", "unpushed feature")
        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], 1)
        self.assertEqual(data["repos"][0]["behind"], "unknown")
        self.assertTrue(data["needs_save"])

        # 3. Detached HEAD with unpushed commit -> ahead=1, needs_save=True
        head_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "checkout", "--detach", head_sha)
        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], 1)
        self.assertTrue(data["needs_save"])

        # 4. Deleted/pruned upstream with unpushed commit -> ahead=1, needs_save=True
        _git(repo, "checkout", "-b", "pruned-branch", "origin/main")
        _git(repo, "push", "-u", "origin", "pruned-branch")
        (repo / "local.txt").write_text("extra\n", encoding="utf-8")
        _git(repo, "add", "local.txt")
        _git(repo, "commit", "-m", "ahead of deleted upstream")
        _git(repo, "push", "origin", "--delete", "pruned-branch")
        _git(repo, "fetch", "--prune", "origin")
        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], 1)
        self.assertEqual(data["repos"][0]["behind"], "unknown")
        self.assertTrue(data["needs_save"])

        # 5. Repo with no remote refs -> ahead="unknown", needs_save=True
        no_remote_repo = self.root / "no-remote-repo"
        _init_repo(no_remote_repo, with_remote=False)
        rc, out, _ = self._run_cli(["--repo", str(no_remote_repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], "unknown")
        self.assertEqual(data["repos"][0]["behind"], "unknown")
        self.assertTrue(data["needs_save"])

        # 6. Clean pushed repo with a git stash -> stash_count=1, needs_save=True
        stash_repo = self.root / "stash-repo"
        _init_repo(stash_repo, with_remote=True)
        (stash_repo / "README.md").write_text("# Stashed\n", encoding="utf-8")
        _git(stash_repo, "stash", "push", "-m", "wip")
        rc, out, _ = self._run_cli(["--repo", str(stash_repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["dirty_count"], 0)
        self.assertEqual(data["repos"][0]["ahead"], 0)
        self.assertEqual(data["repos"][0]["stash_count"], 1)
        self.assertTrue(data["needs_save"])

        # 7. Branch tracking a local branch that is ahead of remote -> ahead=1, needs_save=True
        local_track_repo = self.root / "local-track-repo"
        _init_repo(local_track_repo, with_remote=True)
        (local_track_repo / "unpushed.txt").write_text("local\n", encoding="utf-8")
        _git(local_track_repo, "add", "unpushed.txt")
        _git(local_track_repo, "commit", "-m", "local main ahead")
        _git(local_track_repo, "checkout", "--track", "main", "-b", "topic")
        rc, out, _ = self._run_cli(["--repo", str(local_track_repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["repos"][0]["ahead"], 1)
        self.assertEqual(data["repos"][0]["behind"], "unknown")
        self.assertTrue(data["needs_save"])

    def test_truncated_file_lists_keep_full_counts_and_require_repo_or_worktree(self):
        rc_empty, _, err_empty = self._run_cli(["--quiet"])
        self.assertEqual(rc_empty, 1)
        self.assertIn("--repo", err_empty)

        repo = self.root / "many-files-repo"
        _init_repo(repo, with_remote=True)
        for idx in range(30):
            (repo / f"note_{idx:02d}.md").write_text("x\n", encoding="utf-8")

        rc, out, _ = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        r0 = data["repos"][0]
        self.assertEqual(r0["dirty_count"], 30)
        self.assertEqual(r0["modified_count"], 0)
        self.assertEqual(r0["untracked_count"], 30)
        self.assertTrue(r0["files_truncated"])
        self.assertEqual(len(r0["untracked_files"]), 25)

        rc_q, out_q, _ = self._run_cli(["--repo", str(repo), "--quiet"])
        self.assertEqual(rc_q, 0)
        self.assertIn("dirty=30 (mod=0, untracked=30) [list truncated]", out_q)

    def test_sanitized_errors_for_oserror_and_timeout(self):
        repo = self.root / "err-repo"
        _init_repo(repo, with_remote=True)
        brain = self.root / "brain"
        missing_transcript = brain / "secret-dir" / "transcript.jsonl"

        with mock.patch.object(
            handoff_check.session_stats,
            "build_report",
            side_effect=OSError(
                2, "No such file or directory", str(missing_transcript)
            ),
        ):
            rc, out, err = self._run_cli(
                [
                    "--repo",
                    str(repo),
                    "--transcript",
                    str(missing_transcript),
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertIn("transcript.jsonl", data["stats_error"])
        self.assertNotIn("/Users/", data["stats_error"])
        self.assertNotIn("/home/", data["stats_error"])
        self.assertNotIn(str(self.root), data["stats_error"])
        self.assertNotIn(str(self.root), out)

        timeout_exc = subprocess.TimeoutExpired(
            cmd=["git", "--no-optional-locks", "-C", str(repo), "status", "-z"],
            timeout=5,
        )
        with mock.patch.object(handoff_check, "_run_git", side_effect=timeout_exc):
            rc_t, out_t, err_t = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc_t, 1)
        self.assertEqual(out_t, "")
        self.assertIn("git status timed out after 5s", err_t)
        self.assertNotIn("/Users/", err_t)
        self.assertNotIn("/home/", err_t)
        self.assertNotIn(str(repo), err_t)
        self.assertNotIn(str(self.root), err_t)

    def test_non_ascii_and_renamed_paths_with_z_parsing(self):
        repo = self.root / "unicode-repo"
        _init_repo(repo, with_remote=True)
        (repo / "café.txt").write_text("v1\n", encoding="utf-8")
        _git(repo, "add", "café.txt")
        _git(repo, "commit", "-m", "add non-ascii file")
        _git(repo, "push")

        # Modify tracked non-ASCII file, rename README.md, and add untracked non-ASCII temp file
        (repo / "café.txt").write_text("v2\n", encoding="utf-8")
        _git(repo, "mv", "README.md", "renamed file.md")
        (repo / "naïve.tmp").write_text("temp\n", encoding="utf-8")

        rc, out, err = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        r0 = data["repos"][0]
        self.assertEqual(r0["modified_files"], ["café.txt", "renamed file.md"])
        self.assertEqual(r0["untracked_files"], ["naïve.tmp"])
        self.assertEqual(r0["dirty_count"], 3)
        self.assertEqual(
            [c["path"] for c in data["throwaway_candidates"]],
            ["naïve.tmp"],
        )

        rc_txt, out_txt, _ = self._run_cli(["--repo", str(repo)])
        self.assertEqual(rc_txt, 0)
        self.assertIn("Untracked test/temp files (1", out_txt)
        self.assertIn("naïve.tmp", out_txt)

    def test_nested_untracked_temp_files_and_show_untracked_no(self):
        repo = self.root / "untracked-cfg-repo"
        _init_repo(repo, with_remote=True)
        _git(repo, "config", "status.showUntrackedFiles", "no")

        nested_dir = repo / "new_dir" / "sub"
        nested_dir.mkdir(parents=True)
        (nested_dir / "test_scratch.tmp").write_text("temp\n", encoding="utf-8")
        (nested_dir / "notes.md").write_text("keep\n", encoding="utf-8")

        rc, out, err = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertTrue(data["needs_save"])
        r0 = data["repos"][0]
        self.assertEqual(r0["dirty_count"], 2)
        self.assertEqual(
            r0["untracked_files"],
            ["new_dir/sub/notes.md", "new_dir/sub/test_scratch.tmp"],
        )
        self.assertEqual(
            [c["path"] for c in data["throwaway_candidates"]],
            ["new_dir/sub/test_scratch.tmp"],
        )

    def test_oversized_and_non_regular_transcript_preserve_git_receipt(self):
        repo = self.root / "transcript-valerr-repo"
        _init_repo(repo, with_remote=True)
        brain = self.root / "brain"

        # 1. Non-regular transcript (directory at transcript.jsonl)
        conv_dir = "33333333-3333-3333-3333-333333333333"
        bad_transcript = (
            brain / conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
        )
        bad_transcript.mkdir(parents=True, exist_ok=True)
        rc_d, out_d, err_d = self._run_cli(
            [
                "--repo",
                str(repo),
                "--conversation-id",
                conv_dir,
                "--brain-dir",
                str(brain),
                "--json",
            ]
        )
        self.assertEqual(rc_d, 0)
        self.assertEqual(err_d, "")
        data_d = json.loads(out_d)
        self.assertEqual(len(data_d["repos"]), 1)
        self.assertIsNone(data_d["session_stats"])
        self.assertIn("not a regular file", data_d["stats_error"])

        # 2. Oversized transcript (> MAX_TRANSCRIPT_BYTES)
        conv_big = "44444444-4444-4444-4444-444444444444"
        big_transcript = (
            brain / conv_big / ".system_generated" / "logs" / "transcript.jsonl"
        )
        _write_jsonl(
            big_transcript,
            [{"type": "USER_INPUT", "created_at": "2027-01-02T09:00:00Z"}],
        )
        with mock.patch.object(handoff_check.session_stats, "MAX_TRANSCRIPT_BYTES", 10):
            rc_b, out_b, err_b = self._run_cli(
                [
                    "--repo",
                    str(repo),
                    "--conversation-id",
                    conv_big,
                    "--brain-dir",
                    str(brain),
                    "--json",
                ]
            )
        self.assertEqual(rc_b, 0)
        self.assertEqual(err_b, "")
        data_b = json.loads(out_b)
        self.assertEqual(len(data_b["repos"]), 1)
        self.assertIsNone(data_b["session_stats"])
        self.assertIn("exceeds size limit", data_b["stats_error"])

    def test_git_stash_and_grep_failures_report_unknown(self):
        repo = self.root / "git-fail-repo"
        _init_repo(repo, with_remote=True)
        real_run_git = handoff_check._run_git

        # 1. Failed git stash list -> stash_count="unknown", needs_save=True
        def stash_fail(repo_dir, args, timeout=5):
            if args[:2] == ("stash", "list"):
                return subprocess.CompletedProcess(
                    args=["git", *args], returncode=128, stdout="", stderr="stash error"
                )
            return real_run_git(repo_dir, args, timeout=timeout)

        with mock.patch.object(handoff_check, "_run_git", side_effect=stash_fail):
            rc_sf, out_sf, err_sf = self._run_cli(["--repo", str(repo), "--json"])
            rc_sf_txt, out_sf_txt, _ = self._run_cli(["--repo", str(repo), "--quiet"])
        self.assertEqual(rc_sf, 0)
        self.assertEqual(err_sf, "")
        data_sf = json.loads(out_sf)
        self.assertEqual(data_sf["repos"][0]["stash_count"], "unknown")
        self.assertTrue(data_sf["needs_save"])
        self.assertEqual(rc_sf_txt, 0)
        self.assertIn("stash=unknown", out_sf_txt)
        self.assertIn("Needs save: yes", out_sf_txt)

        # 2. Timed-out git stash list -> stash_count="unknown", needs_save=True
        def stash_timeout(repo_dir, args, timeout=5):
            if args[:2] == ("stash", "list"):
                raise subprocess.TimeoutExpired(
                    cmd=["git", "-C", str(repo), "stash", "list"], timeout=timeout
                )
            return real_run_git(repo_dir, args, timeout=timeout)

        with mock.patch.object(handoff_check, "_run_git", side_effect=stash_timeout):
            rc_st, out_st, err_st = self._run_cli(["--repo", str(repo), "--json"])
        self.assertEqual(rc_st, 0)
        self.assertEqual(err_st, "")
        data_st = json.loads(out_st)
        self.assertEqual(data_st["repos"][0]["stash_count"], "unknown")
        self.assertTrue(data_st["needs_save"])

        # Add an untracked throwaway file for git grep failure tests
        (repo / "test_check.tmp").write_text("temp\n", encoding="utf-8")

        # 3. Timed-out git grep -> referenced_by_tracked="unknown"
        def grep_timeout(repo_dir, args, timeout=5):
            if args and args[0] == "grep":
                raise subprocess.TimeoutExpired(
                    cmd=["git", "-C", str(repo), "grep"], timeout=timeout
                )
            return real_run_git(repo_dir, args, timeout=timeout)

        with mock.patch.object(handoff_check, "_run_git", side_effect=grep_timeout):
            rc_gt, out_gt, err_gt = self._run_cli(["--repo", str(repo), "--json"])
            rc_gt_txt, out_gt_txt, _ = self._run_cli(["--repo", str(repo), "--quiet"])
        self.assertEqual(rc_gt, 0)
        self.assertEqual(err_gt, "")
        data_gt = json.loads(out_gt)
        self.assertEqual(
            data_gt["throwaway_candidates"][0]["referenced_by_tracked"], "unknown"
        )
        self.assertEqual(rc_gt_txt, 0)
        self.assertIn("reference status unknown", out_gt_txt)

        # 4. Failed git grep (exit 2) -> referenced_by_tracked="unknown"
        def grep_fail(repo_dir, args, timeout=5):
            if args and args[0] == "grep":
                return subprocess.CompletedProcess(
                    args=["git", *args], returncode=2, stdout="", stderr="grep failed"
                )
            return real_run_git(repo_dir, args, timeout=timeout)

        with mock.patch.object(handoff_check, "_run_git", side_effect=grep_fail):
            rc_gf, out_gf, err_gf = self._run_cli(["--repo", str(repo), "--json"])
            rc_gf_txt, out_gf_txt, _ = self._run_cli(["--repo", str(repo), "--quiet"])
        self.assertEqual(rc_gf, 0)
        self.assertEqual(err_gf, "")
        data_gf = json.loads(out_gf)
        self.assertEqual(
            data_gf["throwaway_candidates"][0]["referenced_by_tracked"], "unknown"
        )
        self.assertEqual(rc_gf_txt, 0)
        self.assertIn("reference status unknown", out_gf_txt)


if __name__ == "__main__":
    unittest.main()
