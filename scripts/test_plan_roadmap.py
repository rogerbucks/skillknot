"""Tests for the plan-roadmap renderer script.

Run from the repo root: python3 -m unittest discover -s scripts
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT_DIR = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "plan-roadmap"
    / "skills"
    / "plan-roadmap"
    / "scripts"
)
sys.path.insert(0, str(SCRIPT_DIR))
import render_roadmap


def sample_payload() -> dict:
    return {
        "schema": "roadmap-v1",
        "owner_repo": "example-org/core-app",
        "repos": ["core-app", "tool-kit"],
        "header": {
            "page_title": "Sample Roadmap",
            "title": "Sample Cross-Repo Roadmap",
            "subtitle": "Coordinated delivery across two repos.",
            "badges": [{"label": "v1.0", "tone": "success", "dot": True}],
        },
        "milestones": [
            {"id": "step0", "label": "Step 0", "sub": "Setup", "state": "active"},
            {"id": "ship1", "label": "Ship 1", "sub": "Core", "state": "next"},
        ],
        "stages": [
            {
                "id": "step0",
                "code": "Step 0",
                "title": "Initial Setup",
                "subtitle": "Land CI gate first",
                "tag": "Now",
                "accent": "var(--chart-1)",
                "isMilestone": False,
                "covers": ["CI Gate (#10)", "Cleanup (#11)"],
                "items": [
                    {
                        "id": "ci-gate",
                        "repo": "core-app",
                        "kind": "work",
                        "status": "active",
                        "owners": ["Maintainer"],
                        "title": "Land CI gate",
                        "summary": "Merge PR #10 for automated checks.",
                        "refs": [{"n": 10, "pr": True}],
                        "prereqs": ["Secrets configured"],
                        "acceptance": ["PR #10 merged"],
                    },
                    {
                        "id": "cleanup",
                        "repo": "core-app",
                        "kind": "work",
                        "status": "done",
                        "owners": ["Owner"],
                        "title": "Retire old token",
                        "summary": "Old token deleted.",
                        "refs": [{"n": 11}],
                        "prereqs": ["Done"],
                        "acceptance": ["Token removed"],
                    },
                ],
            },
            {
                "id": "ship1",
                "code": "Ship 1",
                "title": "Core Features",
                "subtitle": "Build core engine and helper skill",
                "tag": "Next",
                "accent": "var(--chart-2)",
                "isMilestone": True,
                "covers": ["Engine (#20)", "Helper Skill (#5)"],
                "items": [
                    {
                        "id": "engine",
                        "repo": "core-app",
                        "kind": "work",
                        "status": "planned",
                        "owners": ["Maintainer"],
                        "title": "Build core engine",
                        "summary": "Implement engine pipeline.",
                        "refs": [{"n": 20}],
                        "prereqs": ["Step 0 complete"],
                        "acceptance": ["Tests pass"],
                    },
                    {
                        "id": "helper-skill",
                        "repo": "tool-kit",
                        "kind": "work",
                        "status": "planned",
                        "owners": ["Maintainer"],
                        "title": "Publish helper skill",
                        "summary": "Ship skill in tool-kit.",
                        "refs": [{"n": 5}],
                        "prereqs": ["Lint clean"],
                        "acceptance": ["Skill merged"],
                    },
                ],
            },
        ],
        "parked": [
            {"repo": "core-app", "n": 99, "title": "Future plugin", "note": "Later"}
        ],
        "not_agreed": [{"repo": "core-app", "n": 88, "title": "Hard delete history"}],
    }


class RenderRoadmapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_extract_roadmap_json_from_markdown_issue_body(self):
        payload = sample_payload()
        markdown = (
            "Intro paragraph.\n\n```json\n"
            + json.dumps(payload, indent=2)
            + "\n```\n\nTrailing notes.\n"
        )
        extracted = render_roadmap.extract_roadmap_json(markdown)
        self.assertEqual(extracted["schema"], "roadmap-v1")
        self.assertEqual(len(extracted["stages"]), 2)

    def test_extract_roadmap_json_raises_when_missing(self):
        with self.assertRaises(ValueError):
            render_roadmap.extract_roadmap_json("No json block here.")

    def test_offline_render_html_and_script_report(self):
        in_file = self.root / "roadmap.json"
        out_file = self.root / "roadmap.html"
        in_file.write_text(json.dumps(sample_payload()), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = render_roadmap.main(
                ["--input", str(in_file), "--out", str(out_file), "--offline"]
            )
        self.assertEqual(rc, 0)
        stdout = buf.getvalue()
        self.assertIn("=== SCRIPT REPORT ===", stdout)
        self.assertIn("Status: OK (exit 0)", stdout)

        html_text = out_file.read_text(encoding="utf-8")
        # Default collapsed vertical roadmap + expand/collapse + filters + GitHub link helpers
        self.assertIn("view: 'train'", html_text)
        self.assertIn("expanded: {}", html_text)
        self.assertIn("btn-expand-all", html_text)
        self.assertIn("btn-collapse-all", html_text)
        self.assertIn("repo-filters", html_text)
        self.assertIn("Covers:", html_text)
        self.assertIn("https://github.com/", html_text)
        self.assertIn("CI Gate (#10)", html_text)
        self.assertIn("var(--background)", html_text)
        self.assertIn("var(--chart-1)", html_text)

    def test_live_gh_auto_done_and_next_skips_completed_stage(self):
        payload = sample_payload()
        issue_md = "Canonical roadmap.\n\n```json\n" + json.dumps(payload) + "\n```\n"

        def fake_runner(cmd, **_kwargs):
            if cmd[:3] == ["gh", "issue", "view"]:
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"body": issue_md}), stderr=""
                )
            if cmd[:3] == ["gh", "api", "graphql"]:
                query = cmd[-1]
                if 'name: "core-app"' in query:
                    # PR #10 is MERGED, #11 is CLOSED, #20 is OPEN -> Step 0 fully done!
                    data = {
                        "data": {
                            "repository": {
                                "r10": {
                                    "__typename": "PullRequest",
                                    "state": "MERGED",
                                    "merged": True,
                                },
                                "r11": {"__typename": "Issue", "state": "CLOSED"},
                                "r20": {"__typename": "Issue", "state": "OPEN"},
                            }
                        }
                    }
                else:
                    data = {
                        "data": {
                            "repository": {
                                "r5": {"__typename": "Issue", "state": "OPEN"}
                            }
                        }
                    }
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps(data), stderr=""
                )
            raise AssertionError(f"Unexpected command: {cmd}")

        out_file = self.root / "live.html"
        args = render_roadmap.build_parser().parse_args(
            [
                "--issue",
                "example-org/core-app#42",
                "--out",
                str(out_file),
                "--next",
                "--json",
            ]
        )
        result = render_roadmap.run(args, runner=fake_runner)
        self.assertEqual(result["auto_done_count"], 1)
        self.assertEqual(result["stages_remaining"], 1)
        # Step 0 is now completely done, so --next must advance to Ship 1!
        self.assertEqual(result["next_stage"]["id"], "ship1")
        self.assertEqual(len(result["next_items"]), 2)
        self.assertEqual(
            result["next_items"][0]["refs"][0]["url"],
            "https://github.com/example-org/core-app/issues/20",
        )
        self.assertEqual(
            result["next_items"][1]["refs"][0]["url"],
            "https://github.com/example-org/tool-kit/issues/5",
        )
        self.assertTrue(out_file.is_file())

    def test_next_cli_prints_outstanding_before_script_report(self):
        in_file = self.root / "roadmap.json"
        out_file = self.root / "roadmap.html"
        in_file.write_text(json.dumps(sample_payload()), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = render_roadmap.main(
                [
                    "--input",
                    str(in_file),
                    "--out",
                    str(out_file),
                    "--offline",
                    "--next",
                ]
            )
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Next stage: Step 0 — Initial Setup (1 outstanding)", out)
        self.assertIn("Land CI gate", out)
        self.assertIn("https://github.com/example-org/core-app/pull/10", out)
        self.assertIn("=== SCRIPT REPORT ===", out)
        self.assertLess(out.index("Next stage:"), out.index("=== SCRIPT REPORT ==="))

    def test_graceful_fallback_when_gh_graphql_fails(self):
        in_file = self.root / "roadmap.json"
        out_file = self.root / "fallback.html"
        in_file.write_text(json.dumps(sample_payload()), encoding="utf-8")

        def failing_runner(cmd, **_kwargs):
            return subprocess.CompletedProcess(
                cmd, 1, stdout="", stderr="rate limit exceeded"
            )

        args = render_roadmap.build_parser().parse_args(
            ["--input", str(in_file), "--out", str(out_file)]
        )
        result = render_roadmap.run(args, runner=failing_runner)
        self.assertEqual(result["status"], "OK")
        self.assertGreaterEqual(len(result["warnings"]), 1)
        self.assertTrue(out_file.is_file())

    def test_inline_woff2_fonts_embedded_when_provided(self):
        in_file = self.root / "roadmap.json"
        out_file = self.root / "fonts.html"
        sans_font = self.root / "Sans.woff2"
        mono_font = self.root / "Mono.woff2"
        in_file.write_text(json.dumps(sample_payload()), encoding="utf-8")
        sans_font.write_bytes(b"wOF2-SANS-DATA")
        mono_font.write_bytes(b"wOF2-MONO-DATA")

        rc = render_roadmap.main(
            [
                "--input",
                str(in_file),
                "--out",
                str(out_file),
                "--offline",
                "--font-sans",
                str(sans_font),
                "--font-mono",
                str(mono_font),
                "--quiet",
            ]
        )
        self.assertEqual(rc, 0)
        html_text = out_file.read_text(encoding="utf-8")
        self.assertIn("font-family: 'RoadmapSans'", html_text)
        self.assertIn("font-family: 'RoadmapMono'", html_text)
        self.assertIn("data:font/woff2;base64,", html_text)
        self.assertIn("system-ui, -apple-system, sans-serif", html_text)
        self.assertIn("ui-monospace, SFMono-Regular", html_text)
        self.assertIn('"updated_label": "Updated ', html_text)
        self.assertIn('"generated_at": "', html_text)

    def test_json_output_includes_generated_at_iso8601(self):
        in_file = self.root / "roadmap.json"
        out_file = self.root / "out.html"
        in_file.write_text(json.dumps(sample_payload()), encoding="utf-8")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = render_roadmap.main(
                [
                    "--input",
                    str(in_file),
                    "--out",
                    str(out_file),
                    "--offline",
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertIn("generated_at", parsed)
        self.assertRegex(
            parsed["generated_at"],
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$",
        )
        self.assertTrue(parsed["updated_label"].startswith("Updated "))


if __name__ == "__main__":
    unittest.main()
