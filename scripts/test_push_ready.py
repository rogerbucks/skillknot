import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import push_ready


def proc(cmd, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)


class PushReadyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".githooks").mkdir()
        (self.root / ".githooks" / "pre-push").write_text(
            "#!/bin/sh\nexit 0\n", encoding="utf-8"
        )
        (self.root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_docs_only_detection(self):
        self.assertTrue(push_ready.is_docs_only(["README.md", "docs/setup.md"]))
        self.assertFalse(push_ready.is_docs_only([]))
        self.assertFalse(push_ready.is_docs_only(["docs/.md"]))
        self.assertFalse(push_ready.is_docs_only(["docs/sub/nested.md"]))
        self.assertFalse(push_ready.is_docs_only(["README.md", "AGENTS.md"]))
        self.assertFalse(
            push_ready.is_docs_only(
                ["docs/setup.md", "plugins/foo/skills/foo/SKILL.md"]
            )
        )
        self.assertFalse(push_ready.is_docs_only([".github/workflows/review.yml"]))

    def test_verdict_parsing_accepts_backticks_and_fails_closed_on_block_or_missing(
        self,
    ):
        self.assertEqual(
            push_ready.parse_verdict("`Verdict: PASS`\nLooks clean."), "PASS"
        )
        self.assertEqual(
            push_ready.parse_verdict("**Verdict: BLOCK**\n- bad path"), "BLOCK"
        )
        self.assertEqual(
            push_ready.parse_verdict("Verdict: PASS\nVerdict: BLOCK"), "BLOCK"
        )
        self.assertEqual(push_ready.parse_verdict("No structured line here"), "MISSING")

    def test_refuses_main_branch(self):
        args = push_ready.build_parser().parse_args([])
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            return proc(cmd, 0, stdout="main\n")

        code, report = push_ready.run_pipeline(args, root=self.root, runner=fake_runner)
        self.assertEqual(code, 1)
        self.assertEqual(report["step"], "branch")
        self.assertEqual(len(calls), 1)

    def test_rename_from_script_to_doc_still_triggers_ai_review(self):
        args = push_ready.build_parser().parse_args(["--dry-run"])
        reviewed = []

        def fake_runner(cmd, **kwargs):
            if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
                return proc(cmd, 0, stdout="feat/rename\n")
            if cmd[0] == "sh":
                return proc(cmd, 0)
            if cmd[:3] == ["git", "diff", "--name-status"]:
                return proc(cmd, 0, stdout="R100\tscripts/old.py\tdocs/new.md\n")
            if cmd[:2] == ["git", "diff"]:
                return proc(
                    cmd, 0, stdout="diff --git a/scripts/old.py b/docs/new.md\n"
                )
            if cmd[0] == "agy":
                reviewed.append(cmd)
                return proc(cmd, 0, stdout="`Verdict: PASS`\nClean.")
            raise AssertionError(f"Unexpected call: {cmd}")

        code, report = push_ready.run_pipeline(
            args,
            root=self.root,
            runner=fake_runner,
            which=lambda name: "/usr/local/bin/agy",
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(reviewed), 1)
        self.assertEqual(report["review"], "passed")

    def test_blocks_push_when_review_returns_block(self):
        args = push_ready.build_parser().parse_args([])
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
                return proc(cmd, 0, stdout="feat/review-gate\n")
            if cmd[0] == "sh":
                return proc(cmd, 0)
            if cmd[:3] == ["git", "diff", "--name-status"]:
                return proc(cmd, 0, stdout="M\tscripts/check.py\n")
            if cmd[:2] == ["git", "diff"]:
                return proc(
                    cmd, 0, stdout="diff --git a/scripts/check.py b/scripts/check.py\n"
                )
            if cmd[0] == "agy":
                return proc(cmd, 0, stdout="Verdict: BLOCK\n- scripts/check.py:12 leak")
            raise AssertionError(f"Unexpected call: {cmd}")

        code, report = push_ready.run_pipeline(
            args,
            root=self.root,
            runner=fake_runner,
            which=lambda name: "/usr/local/bin/agy",
        )
        self.assertEqual(code, 1)
        self.assertEqual(report["step"], "review")
        self.assertEqual(report["verdict"], "BLOCK")
        self.assertFalse(any(c[:2] == ["git", "push"] for c in calls))

    def test_happy_path_pushes_and_marks_draft_ready(self):
        args = push_ready.build_parser().parse_args([])
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append(cmd)
            if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
                return proc(cmd, 0, stdout="feat/review-gate\n")
            if cmd[0] == "sh":
                return proc(cmd, 0)
            if cmd[:3] == ["git", "diff", "--name-status"]:
                return proc(cmd, 0, stdout="M\tscripts/check.py\n")
            if cmd[:2] == ["git", "diff"]:
                return proc(
                    cmd, 0, stdout="diff --git a/scripts/check.py b/scripts/check.py\n"
                )
            if cmd[0] == "agy":
                return proc(cmd, 0, stdout="`Verdict: PASS`\nClean.")
            if cmd[:2] == ["git", "push"]:
                return proc(cmd, 0)
            if cmd[:3] == ["gh", "pr", "view"]:
                return proc(
                    cmd,
                    0,
                    stdout=json.dumps(
                        {"number": 42, "isDraft": True, "url": "https://example.org/42"}
                    ),
                )
            if cmd[:3] == ["gh", "pr", "ready"]:
                return proc(cmd, 0)
            raise AssertionError(f"Unexpected call: {cmd}")

        code, report = push_ready.run_pipeline(
            args,
            root=self.root,
            runner=fake_runner,
            which=lambda name: "/usr/local/bin/agy",
        )
        self.assertEqual(code, 0)
        self.assertEqual(report["review"], "passed")
        self.assertIn("marked-ready (#42)", str(report["pr"]))
        self.assertIn(["gh", "pr", "ready"], calls)

    def test_docs_only_skips_ai_reviewer_and_prints_script_report(self):
        def fake_runner(cmd, **kwargs):
            if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
                return proc(cmd, 0, stdout="docs/readme\n")
            if cmd[0] == "sh":
                return proc(cmd, 0)
            if cmd[:3] == ["git", "diff", "--name-status"]:
                return proc(cmd, 0, stdout="M\tREADME.md\nA\tdocs/guide.md\n")
            raise AssertionError(f"Unexpected call in dry-run docs-only: {cmd}")

        out = io.StringIO()
        err = io.StringIO()
        with (
            mock.patch.object(push_ready, "default_runner", side_effect=fake_runner),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = push_ready.main(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("=== SCRIPT REPORT ===", out.getvalue())
        self.assertIn("docs-only-fast-pass", out.getvalue())


if __name__ == "__main__":
    unittest.main()
