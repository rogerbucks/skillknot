"""Tests for review_gate.py, its receipts and its installer.

Run from the repo root: python3 -m unittest discover -s scripts
"""

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import install_review_gate

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "adversarial-review"
SKILL = PLUGIN / "skills" / "adversarial-review"
sys.path.insert(0, str(SKILL / "scripts"))

import _common
import preflight
import review_gate


def claude(prompt, kind="adversarial-review:adversarial-reviewer"):
    return json.dumps(
        {"tool_name": "Agent", "tool_input": {"subagent_type": kind, "prompt": prompt}}
    )


def antigravity(*calls):
    subagents = [{"TypeName": kind, "Prompt": prompt} for kind, prompt in calls]
    return json.dumps(
        {"toolCall": {"name": "invoke_subagent", "args": {"Subagents": subagents}}}
    )


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.receipts = self.root / "receipts"
        self.overlay = self.root / "overlay.md"
        self.terms = self.root / "blocked-terms.md"
        for obj, name, value in (
            (preflight, "RECEIPT_DIR", self.receipts),
            (preflight, "OVERLAY_FILE", self.overlay),
            (_common, "DEFAULT_TERMS_FILE", self.terms),
        ):
            patcher = mock.patch.object(obj, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.note = self.root / "note.md"
        self.note.write_text("Plain text.\n", encoding="utf-8")

    def scan(self, **options):
        options = {"sensitivity": "general", "receipt": True, **options}
        return preflight.run_preflight([str(self.note)], **options)

    def line(self):
        res, _ = self.scan(provider="acme", owner_approved=True)
        return f"Review it.\nReceipt: {res['receipt']}\n"

    def decide(self, raw, later=0):
        return review_gate.decide(raw, self.receipts, time.time() + later)

    def test_good_receipt_lets_the_reviewer_start_in_both_tools(self):
        line = self.line()
        self.assertIsNone(self.decide(claude(line)))
        self.assertIsNone(self.decide(antigravity(("adversarial-reviewer", line))))
        single = json.dumps(
            {
                "toolCall": {
                    "name": "invoke_subagent",
                    "args": {"TypeName": "adversarial-reviewer", "Prompt": line},
                }
            }
        )
        self.assertIsNone(self.decide(single))
        single_no_receipt = json.dumps(
            {
                "toolCall": {
                    "name": "invoke_subagent",
                    "args": {"TypeName": "adversarial-reviewer", "Prompt": "go"},
                }
            }
        )
        self.assertIn("no `Receipt", self.decide(single_no_receipt))
        single_missing_prompt = json.dumps(
            {
                "toolCall": {
                    "name": "invoke_subagent",
                    "args": {"TypeName": "adversarial-reviewer"},
                }
            }
        )
        self.assertIn("no `Receipt", self.decide(single_missing_prompt))

    def test_reviewer_without_a_good_receipt_is_stopped(self):
        line = self.line()
        self.assertIn("no `Receipt", self.decide(claude("Review it.")))
        self.assertIn("missing", self.decide(claude("Receipt: " + "0" * 32)))
        self.assertIn("hour old", self.decide(claude(line), later=3700))
        # One good call does not cover a second one beside it.
        self.assertIsNotNone(
            self.decide(
                antigravity(
                    ("adversarial-reviewer", line), ("adversarial-reviewer", "go")
                )
            )
        )
        self.note.write_text("Plain text, now edited.\n", encoding="utf-8")
        self.assertIn("changed after preflight", self.decide(claude(line)))

    def test_damaged_receipt_is_refused(self):
        self.receipts.mkdir()
        for body in ("", "[]", "{}", '{"createdAt": "x", "tier": 1, "files": 2}'):
            (self.receipts / ("a" * 32 + ".json")).write_text(body, encoding="utf-8")
            self.assertIsNotNone(self.decide(claude("Receipt: " + "a" * 32)), body)

    def test_other_subagents_are_never_touched(self):
        self.assertIsNone(self.decide(claude("adversarial-reviewer notes", "Explore")))
        self.assertIsNone(self.decide(antigravity(("researcher", "look"))))
        self.assertIsNone(self.decide("not json"))

    def test_unknown_event_shape_that_names_the_reviewer_is_stopped(self):
        self.assertIsNotNone(self.decide('{"new": "adversarial-reviewer"}'))
        self.assertIsNotNone(self.decide("broken { adversarial-reviewer"))

    def test_single_subagent_antigravity_and_last_user_input_cases(self):
        line = self.line()
        stale_receipt = "Receipt: " + "0" * 32
        self.assertIsNone(
            self.decide(
                json.dumps(
                    {
                        "toolCall": {
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": "adversarial-reviewer",
                                "Prompt": line,
                            },
                        },
                        "lastUserInput": stale_receipt,
                    }
                )
            )
        )
        self.assertIsNone(
            self.decide(
                json.dumps(
                    {
                        "toolCall": {
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": "self",
                                "Prompt": "Discuss adversarial-reviewer workflow",
                            },
                        },
                        "lastUserInput": "Run adversarial-reviewer",
                    }
                )
            )
        )
        self.assertIn(
            "no `Receipt",
            self.decide(
                json.dumps(
                    {
                        "toolCall": {
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": "adversarial-reviewer",
                                "Prompt": "Review it.",
                            },
                        },
                        "lastUserInput": line,
                    }
                )
            ),
        )
        self.assertIsNone(
            self.decide(
                json.dumps(
                    {
                        "toolCall": {
                            "name": "invoke_subagent",
                            "args": json.dumps(
                                {"TypeName": "adversarial-reviewer", "Prompt": line}
                            ),
                        }
                    }
                )
            )
        )
        self.assertIn(
            "no `Receipt",
            self.decide(
                json.dumps(
                    {
                        "toolCall": {
                            "name": "invoke_subagent",
                            "args": json.dumps(
                                {"TypeName": "adversarial-reviewer", "Prompt": "go"}
                            ),
                        }
                    }
                )
            ),
        )
        for bad_args in (
            ["adversarial-reviewer"],
            {"other": "adversarial-reviewer"},
            "not json adversarial-reviewer",
        ):
            self.assertIsNotNone(
                self.decide(
                    json.dumps(
                        {"toolCall": {"name": "invoke_subagent", "args": bad_args}}
                    )
                ),
                bad_args,
            )

    def test_script_answers_in_each_tools_format(self):
        def run(style, raw):
            done = subprocess.run(
                [
                    sys.executable,
                    str(SKILL / "scripts/review_gate.py"),
                    "--format",
                    style,
                ],
                input=raw,
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(done.stdout) if done.stdout else None

        denied = run("claude", claude("go"))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIsNone(run("claude", claude("go", "Explore")))
        reviewer = antigravity(("adversarial-reviewer", "go"))
        self.assertEqual(run("antigravity", reviewer)["decision"], "deny")
        other = antigravity(("researcher", "go"))
        self.assertEqual(run("antigravity", other), {"decision": "allow"})

    def test_receipt_needs_an_approved_provider(self):
        for options in ({}, {"provider": "acme"}, {"owner_approved": True}):
            res, code = self.scan(**options)
            self.assertEqual((res["overallTier"], code), ("NEEDS_PROVIDER", 1), options)
            self.assertNotIn("receipt", res)
        self.overlay.write_text(
            "# House rules\n\n- approved-providers: Acme, Other Co\n", encoding="utf-8"
        )
        res, code = self.scan(provider="ACME")
        self.assertEqual((res["overallTier"], code), ("tier2_trusted", 0))
        self.assertEqual(self.scan(provider="acm")[1], 1)
        res, code = self.scan(public_repo=True)
        self.assertEqual((res["overallTier"], code), ("tier3_public", 0))
        self.assertIn("receipt", res)

    def test_no_receipt_for_private_or_blocked_material(self):
        for options in ({"sensitivity": "private"}, {"sensitivity": None}):
            res, _ = self.scan(provider="acme", owner_approved=True, **options)
            self.assertNotIn("receipt", res)
        self.assertFalse(self.receipts.exists())

    def test_receipt_holds_paths_and_hashes_only(self):
        self.line()
        saved = next(self.receipts.glob("*.json"))
        self.assertNotIn("Plain text", saved.read_text(encoding="utf-8"))
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)


class AgentAndSkillTests(unittest.TestCase):
    def test_both_reviewers_share_one_set_of_instructions(self):
        bodies = [
            (PLUGIN / folder / "adversarial-reviewer.md")
            .read_text(encoding="utf-8")
            .split("\n---\n", 1)[1]
            for folder in ("agents", "antigravity/agents")
        ]
        self.assertEqual(*bodies)

    def test_reviewers_can_only_read(self):
        head = (PLUGIN / "agents/adversarial-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("\ntools: Read\n", head)
        head = (PLUGIN / "antigravity/agents/adversarial-reviewer.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("\ntools:\n  - read_file\n  - send_message\nmodel:", head)

    def test_every_command_names_the_skill_folder(self):
        for path in (SKILL / "SKILL.md", SKILL / "references/clean-room-query.md"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"python3 [^\"]", text), path.name)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.claude = self.home / ".claude/settings.json"
        self.other = self.home / ".gemini/config/hooks.json"

    def go(self, *args):
        quiet = io.StringIO()
        with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            return install_review_gate.main(list(args), self.home)

    def test_on_twice_then_off_leaves_other_settings_as_they_were(self):
        mine = {
            "model": "x",
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}], "Stop": []},
        }
        theirs = {"my-hook": {"Stop": []}}
        for path, value in ((self.claude, mine), (self.other, theirs)):
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(value), encoding="utf-8")
        self.assertEqual([self.go(), self.go()], [0, 0])
        groups = json.loads(self.claude.read_text())["hooks"]["PreToolUse"]
        self.assertEqual([g["matcher"] for g in groups], ["Bash", "Agent|Task"])
        self.assertEqual(len(json.loads(self.other.read_text())), 2)
        self.assertTrue((self.home / ".local/share/skillknot/review_gate.py").is_file())
        self.assertEqual(self.go("--uninstall"), 0)
        self.assertEqual(json.loads(self.claude.read_text()), mine)
        self.assertEqual(json.loads(self.other.read_text()), theirs)

    def test_a_settings_file_that_is_not_json_is_left_alone(self):
        self.claude.parent.mkdir(parents=True)
        self.claude.write_text("// note\n{}", encoding="utf-8")
        self.assertEqual(self.go("--tool", "claude"), 1)
        self.assertEqual(self.claude.read_text(), "// note\n{}")
        self.assertFalse(self.other.exists())


if __name__ == "__main__":
    unittest.main()
