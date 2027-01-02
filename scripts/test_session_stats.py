"""Tests for the handoff session_stats.py helper script.

Run from the repo root: python3 -m unittest discover -s scripts
"""

from __future__ import annotations

import io
import json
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
import session_stats


def write_jsonl(path: Path, records: list[object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [rec if isinstance(rec, str) else json.dumps(rec) for rec in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def planner_step(
    created_at: str,
    *,
    model: str = "model-fast-v1",
    input_tokens: int = 1000,
    cache_read_tokens: int = 9000,
    output_tokens: int = 300,
    tool_calls: list[dict[str, object]] | None = None,
    thinking: str = "",
) -> dict[str, object]:
    step: dict[str, object] = {
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": created_at,
        "model": model,
        "input_tokens": input_tokens,
        "cache_read_tokens": cache_read_tokens,
        "output_tokens": output_tokens,
    }
    if thinking:
        step["thinking"] = thinking
    if tool_calls is not None:
        step["tool_calls"] = tool_calls
    return step


class SessionStatsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = session_stats.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_clean_session_json_quiet_and_report_modes(self):
        transcript = self.root / "clean.jsonl"
        write_jsonl(
            transcript,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Review the module.",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    model="model-fast-v1",
                    input_tokens=2000,
                    cache_read_tokens=18000,
                    output_tokens=400,
                    tool_calls=[
                        {"name": "read_file", "args": {"Path": "a.py"}},
                        {"name": "read_file", "args": {"Path": "b.py"}},
                    ],
                ),
                planner_step(
                    "2027-01-02T09:00:30Z",
                    model="model-fast-v1",
                    input_tokens=1000,
                    cache_read_tokens=20000,
                    output_tokens=500,
                    tool_calls=[
                        {"name": "edit_file", "args": {"Path": "a.py"}},
                        {"name": "run_command", "args": {"CommandLine": "pytest"}},
                    ],
                ),
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:01:00Z",
                    "exit_code": 0,
                    "content": "Tests passed.",
                },
            ],
        )

        rc, out, err = self._run_cli(["--transcript", str(transcript), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertEqual(data["turns"], 2)
        self.assertEqual(data["user_turns"], 1)
        self.assertEqual(data["wall_seconds"], 60)
        self.assertEqual(data["fresh_input_tokens"], 3000)
        self.assertEqual(data["cache_read_tokens"], 38000)
        self.assertEqual(data["output_tokens"], 900)
        self.assertEqual(data["peak_context_tokens"], 21000)
        self.assertEqual(data["final_context_tokens"], 21000)
        self.assertEqual(data["cache_hit_pct"], 92.7)
        self.assertEqual(data["models"], ["model-fast-v1"])
        self.assertEqual(data["tool_calls_total"], 4)
        self.assertEqual(data["tool_turns"], 2)
        self.assertEqual(data["avg_tools_per_turn"], 2.0)
        self.assertEqual(data["user_actions"], [])
        self.assertEqual(data["agent_diagnostics"], [])
        self.assertEqual(data["recommendations"], [])

        rc_q, out_q, _ = self._run_cli(["--transcript", str(transcript), "--quiet"])
        self.assertEqual(rc_q, 0)
        self.assertIn("Run stats: 2 turns (1m)", out_q)
        self.assertIn("No issues flagged.", out_q)
        self.assertNotIn("=== SCRIPT REPORT ===", out_q)

        rc_d, out_d, _ = self._run_cli(["--transcript", str(transcript)])
        self.assertEqual(rc_d, 0)
        self.assertIn("=== SCRIPT REPORT ===", out_d)
        self.assertIn("Status: OK (exit 0)", out_d)

    def test_optimisation_recommendations_triggered(self):
        # 1) High-context model switch + single-tool streak + >=150K peak + truncations + write > edit + failed cmds
        transcript = self.root / "heavy.jsonl"
        records: list[object] = [
            planner_step(
                "2027-01-02T09:00:00Z",
                model="model-fast-v1",
                input_tokens=10_000,
                cache_read_tokens=50_000,
                tool_calls=[{"name": "write_file", "args": {}}],
            ),
            planner_step(
                "2027-01-02T09:01:00Z",
                model="model-deep-v1",
                input_tokens=55_000,
                cache_read_tokens=5_000,
                tool_calls=[{"name": "write_file", "args": {}}],
            ),
            planner_step(
                "2027-01-02T09:02:00Z",
                model="model-deep-v1",
                input_tokens=2_000,
                cache_read_tokens=150_000,
                tool_calls=[{"name": "write_file", "args": {}}],
            ),
            planner_step(
                "2027-01-02T09:03:00Z",
                model="model-deep-v1",
                input_tokens=1_000,
                cache_read_tokens=140_000,
                tool_calls=[{"name": "run_command", "args": {}}],
            ),
            planner_step(
                "2027-01-02T09:04:00Z",
                model="model-deep-v1",
                input_tokens=1_000,
                cache_read_tokens=140_000,
                tool_calls=[{"name": "edit_file", "args": {}}],
            ),
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:10Z",
                "exit_code": 1,
                "truncated_fields": ["content"],
                "content": "Normal 100-line file output logged over 4 KB.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:15Z",
                "exit_code": 0,
                "content": "The tool's output was truncated due to being too long.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:20Z",
                "exit_code": 2,
                "content": "The tool's output was truncated due to being too long.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:25Z",
                "exit_code": 0,
                "content": "The tool's output was truncated due to being too long.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:26Z",
                "exit_code": 0,
                "content": "The tool's output was truncated due to being too long.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:27Z",
                "exit_code": 0,
                "content": "The tool's output was truncated due to being too long.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:30Z",
                "exit_code": 1,
                "content": "Error",
            },
        ]
        write_jsonl(transcript, records)

        rc, out, _ = self._run_cli(["--transcript", str(transcript), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["model_switches"], 1)
        self.assertEqual(data["high_ctx_model_switches"], 1)
        self.assertEqual(data["max_single_tool_streak"], 5)
        self.assertEqual(data["peak_context_tokens"], 152_000)
        self.assertEqual(data["truncated_steps"], 5)
        self.assertEqual(data["failed_steps"], 3)
        self.assertEqual(len(data["user_actions"]), 1)
        self.assertIn("Context reached 152K (>=150K ceiling)", data["user_actions"][0])
        self.assertEqual(len(data["agent_diagnostics"]), 4)
        diag_joined = "\n".join(data["agent_diagnostics"])
        self.assertIn("Avoid switching models mid-thread past 50K context", diag_joined)
        self.assertIn("Low parallel batching", diag_joined)
        self.assertIn("Main thread reached 152K peak context", diag_joined)
        self.assertIn("outputs truncated", diag_joined)
        self.assertIn("gh ... --json <fields> --jq", diag_joined)
        recs = data["recommendations"]
        self.assertEqual(len(recs), 4)
        self.assertEqual(recs[0], data["user_actions"][0])

        rc_hh, out_hh, _ = self._run_cli(["--transcript", str(transcript), "--html"])
        self.assertEqual(rc_hh, 0)
        self.assertIn("Action needed", out_hh)
        self.assertIn("Context reached 152K (&gt;=150K ceiling)", out_hh)
        self.assertNotIn("Avoid switching models", out_hh)
        self.assertNotIn("Low parallel batching", out_hh)
        self.assertNotIn("outputs truncated", out_hh)
        self.assertNotIn("gh ... --json", out_hh)

        # 2) Cache bust without model switch + un-delegated reads + write > edit + failed commands
        transcript2 = self.root / "bust_and_reads.jsonl"
        records2: list[object] = [
            planner_step(
                "2027-01-02T09:00:00Z",
                model="model-fast-v1",
                input_tokens=20_000,
                cache_read_tokens=20_000,
                tool_calls=[
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                ],
            ),
            planner_step(
                "2027-01-02T09:10:00Z",
                model="model-fast-v1",
                input_tokens=30_000,
                cache_read_tokens=0,
                tool_calls=[
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                    {"name": "read_file", "args": {}},
                ],
            ),
            planner_step(
                "2027-01-02T09:11:00Z",
                model="model-fast-v1",
                input_tokens=1_000,
                cache_read_tokens=35_000,
                tool_calls=[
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
            ),
            {"type": "GENERIC", "exit_code": 1, "content": "fail 1"},
            {"type": "GENERIC", "exit_code": 1, "content": "fail 2"},
            {"type": "GENERIC", "exit_code": 1, "content": "fail 3"},
        ]
        write_jsonl(transcript2, records2)

        rc2, out2, _ = self._run_cli(["--transcript", str(transcript2), "--json"])
        self.assertEqual(rc2, 0)
        data2 = json.loads(out2)
        self.assertEqual(data2["idle_gaps_over_5m"], 1)
        self.assertEqual(data2["cache_busts"], 1)
        self.assertEqual(data2["user_actions"], [])
        joined2 = "\n".join(data2["agent_diagnostics"])
        self.assertIn("mid-turn KV cache drop(s)", joined2)
        self.assertNotIn(">5m idle pauses", joined2)
        self.assertNotIn("before parking", joined2)
        self.assertIn("8 file reads and 0 subagents", joined2)
        self.assertIn("3 non-scratch write_file rewrites vs 0 edit_file calls", joined2)
        self.assertIn("3 commands exited non-zero", joined2)

        rc2_q, out2_q, _ = self._run_cli(["--transcript", str(transcript2), "--quiet"])
        self.assertEqual(rc2_q, 0)
        self.assertNotIn("User actions:", out2_q)
        self.assertIn("Agent diagnostics:", out2_q)

        rc2_h, out2_h, _ = self._run_cli(["--transcript", str(transcript2), "--html"])
        self.assertEqual(rc2_h, 0)
        self.assertNotIn("Action needed", out2_h)
        self.assertNotIn("Optimisations", out2_h)
        self.assertNotIn("KV cache drop", out2_h)
        self.assertNotIn("write_file rewrites", out2_h)

        # 3) Singular grammar check for 1 file read and 1 subagent at >=100K peak
        recs3 = session_stats.build_recommendations(
            {
                "high_ctx_model_switches": 0,
                "cache_busts": 0,
                "tool_turns": 1,
                "avg_tools_per_turn": 2.0,
                "single_tool_turns": 0,
                "max_single_tool_streak": 0,
                "peak_context_tokens": 105_000,
                "key_tools": {
                    "read_file": 1,
                    "edit_file": 0,
                    "write_file": 0,
                    "run_command": 0,
                    "invoke_subagent": 1,
                    "run_workflow": 0,
                },
                "truncated_steps": 0,
                "failed_steps": 0,
            }
        )
        self.assertEqual(len(recs3), 1)
        self.assertIn("1 file read and 1 subagent;", recs3[0])

    def test_subagent_rollup_with_duplicates_and_cycle_guard(self):
        brain = self.root / "brain"
        parent_id = "11111111-1111-1111-1111-111111111111"
        sub1_id = "22222222-2222-2222-2222-222222222222"
        sub2_id = "33333333-3333-3333-3333-333333333333"
        missing_id = "44444444-4444-4444-4444-444444444444"

        parent_log = (
            brain / parent_id / ".system_generated" / "logs" / "transcript.jsonl"
        )
        sub1_log = brain / sub1_id / ".system_generated" / "logs" / "transcript.jsonl"
        sub2_log = brain / sub2_id / ".system_generated" / "logs" / "transcript.jsonl"

        ignored_uuid = "66666666-6666-6666-6666-666666666666"
        write_jsonl(
            parent_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    tool_calls=[
                        {"name": "read_file", "args": {"Path": "notes.md"}},
                        {"name": "invoke_subagent", "args": {}},
                        {"name": "invoke_subagent", "args": {}},
                    ],
                ),
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:00:01Z",
                    "content": f"File body mentions random UUID {ignored_uuid} without subagent marker.",
                },
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:00:02Z",
                    "content": f"Created the following subagent: {sub1_id}, {sub2_id}, duplicate {sub1_id}, parent {parent_id}, missing {missing_id}",
                },
                planner_step("2027-01-02T09:01:00Z"),
            ],
        )
        # sub1 mentions parent_id back (cycle must not recurse or fail)
        write_jsonl(
            sub1_log,
            [
                planner_step(
                    "2027-01-02T09:00:05Z",
                    input_tokens=500,
                    cache_read_tokens=1500,
                    output_tokens=100,
                    tool_calls=[{"name": "invoke_subagent", "args": {}}],
                ),
                {
                    "type": "GENERIC",
                    "content": f"Returning to {parent_id} and {sub2_id}",
                },
            ],
        )
        write_jsonl(
            sub2_log,
            [
                planner_step(
                    "2027-01-02T09:00:10Z",
                    input_tokens=700,
                    cache_read_tokens=2300,
                    output_tokens=200,
                ),
                planner_step(
                    "2027-01-02T09:00:20Z",
                    input_tokens=300,
                    cache_read_tokens=3000,
                    output_tokens=150,
                ),
            ],
        )

        rc, out, _ = self._run_cli(
            [
                "--conversation-id",
                parent_id,
                "--brain-dir",
                str(brain),
                "--json",
            ]
        )
        self.assertEqual(rc, 0)
        data = json.loads(out)
        sub = data["subagents"]
        self.assertEqual(sub["invoked_ids_found"], 3)
        self.assertEqual(sub["resolved_count"], 2)
        self.assertEqual(sub["turns"], 3)
        self.assertEqual(sub["fresh_input_tokens"], 1500)
        self.assertEqual(sub["cache_read_tokens"], 6800)
        self.assertEqual(sub["output_tokens"], 450)

        rc_q, out_q, _ = self._run_cli(["--transcript", str(parent_log), "--quiet"])
        self.assertEqual(rc_q, 0)
        self.assertIn(
            "Subagents (2/3 logs, 2 calls): 3 turns | in 1.5K + cache 6.8K | out 450",
            out_q,
        )

        # Single invoke_subagent call logging 2 subagent UUIDs (both resolved)
        single_call_log = (
            brain
            / "55555555-5555-5555-5555-555555555555"
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        write_jsonl(
            single_call_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    tool_calls=[{"name": "invoke_subagent", "args": {}}],
                ),
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:00:01Z",
                    "content": json.dumps(
                        {"conversationId": sub1_id, "other": sub2_id}
                    ),
                },
            ],
        )
        rc_single, out_single, _ = self._run_cli(
            ["--transcript", str(single_call_log), "--quiet"]
        )
        self.assertEqual(rc_single, 0)
        self.assertIn("Subagents (2/2 logs, 1 call): 3 turns", out_single)

    def test_empty_and_zero_token_transcripts_report_insufficient_data(self):
        empty_file = self.root / "empty.jsonl"
        empty_file.write_text("", encoding="utf-8")
        rc_e, out_e, _ = self._run_cli(["--transcript", str(empty_file), "--quiet"])
        self.assertEqual(rc_e, 0)
        self.assertIn(
            "Insufficient transcript token data to evaluate session health.", out_e
        )
        self.assertNotIn("No issues flagged.", out_e)

        zero_tok_file = self.root / "zero_tok.jsonl"
        write_jsonl(
            zero_tok_file,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=0,
                    cache_read_tokens=0,
                    output_tokens=20,
                )
            ],
        )
        rc_z, out_z, _ = self._run_cli(["--transcript", str(zero_tok_file), "--quiet"])
        self.assertEqual(rc_z, 0)
        self.assertIn(
            "Insufficient transcript token data to evaluate session health.", out_z
        )
        self.assertNotIn("No issues flagged.", out_z)

    def test_security_symlinks_traversal_malformed_and_no_content_leak(self):
        brain = self.root / "brain"
        conv_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        real_file = self.root / "real.jsonl"
        canary_prompt = "CANARY_PROMPT_TEXT_9941"
        canary_think = "CANARY_THINKING_TEXT_6652"
        canary_cmd = "curl https://example.com --header CANARY_HEADER_1234"

        write_jsonl(
            real_file,
            [
                "not valid json {{{",
                "12345",
                "",
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": canary_prompt,
                },
                planner_step(
                    "2027-01-02T09:00:10Z",
                    model="model-fast-v1;\n$",
                    thinking=canary_think,
                    tool_calls=[
                        {"name": "run_command;rm", "args": {"CommandLine": canary_cmd}},
                    ],
                ),
            ],
        )

        # Malformed JSON lines skipped without crash, and zero canary echo
        rc, out, _ = self._run_cli(["--transcript", str(real_file), "--json"])
        self.assertEqual(rc, 0)
        for canary in (canary_prompt, canary_think, canary_cmd, ";", "$"):
            self.assertNotIn(canary, out)
        data = json.loads(out)
        self.assertEqual(data["malformed_lines"], 2)
        self.assertEqual(data["blank_lines"], 1)
        self.assertEqual(data["turns"], 1)
        self.assertEqual(data["models"], ["model-fast-v1"])

        # Symlink transcript rejected
        link_file = self.root / "link.jsonl"
        link_file.symlink_to(real_file)
        rc_sym, out_sym, _ = self._run_cli(["--transcript", str(link_file)])
        self.assertEqual(rc_sym, 1)
        self.assertIn("Status: FAIL (exit 1)", out_sym)
        self.assertIn("symlink", out_sym.lower())

        # Symlinked parent directory on --transcript rejected
        real_parent = self.root / "real_parent"
        real_parent.mkdir()
        nested_file = real_parent / "nested.jsonl"
        nested_file.write_text("{}\n", encoding="utf-8")
        link_parent = self.root / "link_parent"
        link_parent.symlink_to(real_parent)
        rc_lp, _, err_lp = self._run_cli(
            ["--transcript", str(link_parent / "nested.jsonl"), "--quiet"]
        )
        self.assertEqual(rc_lp, 1)
        self.assertIn("symlink", err_lp.lower())

        # Parent traversal ('..') on --transcript and --brain-dir rejected
        rc_tr, _, err_tr = self._run_cli(
            [
                "--transcript",
                str(self.root / ".." / self.root.name / "real.jsonl"),
                "--quiet",
            ]
        )
        self.assertEqual(rc_tr, 1)
        self.assertIn("traversal", err_tr.lower())

        rc_bd, _, err_bd = self._run_cli(
            [
                "--conversation-id",
                conv_id,
                "--brain-dir",
                str(self.root / ".." / self.root.name),
                "--quiet",
            ]
        )
        self.assertEqual(rc_bd, 1)
        self.assertIn("traversal", err_bd.lower())

        # Symlink intermediate component rejected under brain_dir
        conv_dir = brain / conv_id
        (conv_dir / ".system_generated").mkdir(parents=True)
        real_logs = self.root / "real_logs"
        real_logs.mkdir()
        (real_logs / "transcript.jsonl").write_text("{}\n", encoding="utf-8")
        (conv_dir / ".system_generated" / "logs").symlink_to(real_logs)
        rc_mid, _, err_mid = self._run_cli(
            [
                "--conversation-id",
                conv_id,
                "--brain-dir",
                str(brain),
                "--quiet",
            ]
        )
        self.assertEqual(rc_mid, 1)
        self.assertIn("symlink", err_mid.lower())

        # Traversal conversation-id rejected
        for bad_id in ("../evil", "a/b", "..", ".hidden"):
            rc_bad, _, err_bad = self._run_cli(
                ["--conversation-id", bad_id, "--brain-dir", str(brain), "--quiet"]
            )
            self.assertEqual(rc_bad, 1)
            self.assertIn("Invalid conversation ID", err_bad)

    def test_html_widget_0_1_and_multi_turn_downsampling_and_escaping(self):
        # 0-turn transcript
        empty_file = self.root / "empty_html.jsonl"
        empty_file.write_text("", encoding="utf-8")
        rc0, out0, err0 = self._run_cli(
            ["--transcript", str(empty_file), "--html", "--quiet"]
        )
        self.assertEqual(rc0, 0)
        self.assertEqual(err0, "")
        self.assertIn("<!DOCTYPE html>", out0)
        self.assertIn("<style>", out0)
        self.assertNotIn("<script", out0.lower())
        self.assertIn("@media(min-width:520px)", out0)
        self.assertIn("var(--foreground)", out0)
        self.assertNotIn(":root", out0)
        self.assertNotIn("var(--vscode-", out0)
        self.assertNotIn("var(--app-", out0)
        self.assertNotIn("overflow-y-auto", out0)
        self.assertNotIn("<polyline", out0)
        self.assertNotIn("=== SCRIPT REPORT ===", out0)
        self.assertIn(
            "Insufficient transcript token data to evaluate session health.", out0
        )

        # 1-turn transcript -> flat line and clean widget omits Optimisations block
        one_file = self.root / "one_html.jsonl"
        write_jsonl(
            one_file,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=5000,
                    cache_read_tokens=15000,
                    output_tokens=200,
                )
            ],
        )
        rc1, out1, _ = self._run_cli(["--transcript", str(one_file), "--html"])
        self.assertEqual(rc1, 0)
        self.assertIn('<polyline fill="none" stroke="var(--chart-1)"', out1)
        self.assertIn('points="0,', out1)
        self.assertIn("360,", out1)
        self.assertIn("<circle ", out1)
        self.assertNotIn("No issues flagged.", out1)
        self.assertNotIn("Optimisations", out1)
        self.assertNotIn("=== SCRIPT REPORT ===", out1)

        # 60-turn transcript -> --json keeps bounded context_samples (<=24), no context_history
        many_file = self.root / "many_html.jsonl"
        steps = []
        for idx in range(60):
            ctx_cache = 160_000 if idx == 29 else 20_000 + idx * 1000
            hour = 9 + idx // 60
            minute = idx % 60
            steps.append(
                planner_step(
                    f"2027-01-02T{hour:02d}:{minute:02d}:00Z",
                    input_tokens=5_000,
                    cache_read_tokens=ctx_cache,
                    tool_calls=[
                        {"name": "read_file", "args": {}},
                        {"name": "edit_file", "args": {}},
                    ],
                )
            )
        write_jsonl(many_file, steps)
        rc_j, out_j, _ = self._run_cli(["--transcript", str(many_file), "--json"])
        self.assertEqual(rc_j, 0)
        data = json.loads(out_j)
        self.assertNotIn("context_history", data)
        self.assertLessEqual(len(data["context_samples"]), 24)
        self.assertEqual(len(data["context_samples"]), 24)
        self.assertIn(165_000, data["context_samples"])

        rc_m, out_m, _ = self._run_cli(["--transcript", str(many_file), "--html"])
        self.assertEqual(rc_m, 0)
        self.assertNotIn("<script", out_m.lower())
        self.assertIn("var(--error)", out_m)
        self.assertIn("Action needed", out_m)
        self.assertIn("Context reached 165K (&gt;=150K ceiling)", out_m)
        self.assertNotIn("Main thread reached", out_m)
        self.assertIn("75K", out_m)
        self.assertIn("150K", out_m)
        pts_marker = 'points="'
        start = out_m.index(pts_marker) + len(pts_marker)
        end = out_m.index('"', start)
        points = out_m[start:end].split(" ")
        self.assertEqual(len(points), 24)
        self.assertTrue(points[0].startswith("0.0,"))
        self.assertTrue(points[-1].startswith("360.0,"))

        # Strict HTML escaping on interpolated strings
        crafted_report: dict[str, object] = {
            "turns": 2,
            "user_turns": 1,
            "wall_seconds": 30,
            "fresh_input_tokens": 1000,
            "cache_read_tokens": 9000,
            "output_tokens": 250,
            "peak_context_tokens": 10000,
            "context_samples": [10000, 10000],
            "cache_hit_pct": 90.0,
            "cache_busts": 0,
            "models": ['<script>alert("xss")</script>'],
            "tool_calls_total": 4,
            "tool_turns": 2,
            "avg_tools_per_turn": 2.0,
            "key_tools": {"invoke_subagent": 0},
            "failed_steps": 0,
            "truncated_steps": 0,
            "subagents": {
                "invoked_ids_found": 0,
                "resolved_count": 0,
                "unreadable_count": 0,
                "fresh_input_tokens": 0,
            },
            "user_actions": ['Check "<tag>" & details'],
            "agent_diagnostics": ["Hidden CLI diagnostic"],
            "recommendations": ['Check "<tag>" & details'],
        }
        escaped_html = session_stats.render_html_widget(crafted_report)
        self.assertNotIn('<script>alert("xss")</script>', escaped_html)
        self.assertNotIn("Hidden CLI diagnostic", escaped_html)
        self.assertIn(
            "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", escaped_html
        )
        self.assertIn("Check &quot;&lt;tag&gt;&quot; &amp; details", escaped_html)

        # Error under --html suppresses SCRIPT REPORT
        rc_err, out_err, err_err = self._run_cli(
            ["--transcript", str(self.root / "missing.jsonl"), "--html"]
        )
        self.assertEqual(rc_err, 1)
        self.assertEqual(out_err, "")
        self.assertIn("error:", err_err)

    def test_subagent_permission_error_graceful_skip(self):
        brain = self.root / "brain"
        parent_id = "11111111-1111-1111-1111-111111111111"
        sub1_id = "22222222-2222-2222-2222-222222222222"
        sub2_id = "33333333-3333-3333-3333-333333333333"

        parent_log = (
            brain / parent_id / ".system_generated" / "logs" / "transcript.jsonl"
        )
        sub1_log = brain / sub1_id / ".system_generated" / "logs" / "transcript.jsonl"
        sub2_log = brain / sub2_id / ".system_generated" / "logs" / "transcript.jsonl"

        write_jsonl(
            parent_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    tool_calls=[
                        {"name": "invoke_subagent", "args": {}},
                        {"name": "invoke_subagent", "args": {}},
                    ],
                ),
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:00:01Z",
                    "content": f"Created the following subagent: {sub1_id} and {sub2_id}",
                },
            ],
        )
        write_jsonl(
            sub1_log,
            [
                planner_step(
                    "2027-01-02T09:00:05Z", input_tokens=400, cache_read_tokens=1600
                )
            ],
        )
        write_jsonl(
            sub2_log,
            [
                planner_step(
                    "2027-01-02T09:00:10Z", input_tokens=600, cache_read_tokens=2400
                )
            ],
        )

        orig_parse = session_stats.parse_transcript_file

        def guarded_parse(path, parent_conv_id=None, collect_subagents=True):
            if parent_conv_id == sub1_id:
                raise PermissionError("Operation not permitted")
            return orig_parse(
                path,
                parent_conv_id=parent_conv_id,
                collect_subagents=collect_subagents,
            )

        with mock.patch.object(
            session_stats, "parse_transcript_file", side_effect=guarded_parse
        ):
            rc, out, _ = self._run_cli(
                ["--conversation-id", parent_id, "--brain-dir", str(brain), "--json"]
            )
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data["subagents"]["resolved_count"], 1)
            self.assertEqual(data["subagents"]["unreadable_count"], 1)

            rc_q, out_q, _ = self._run_cli(
                ["--conversation-id", parent_id, "--brain-dir", str(brain), "--quiet"]
            )
            self.assertEqual(rc_q, 0)
            self.assertIn("1/2 logs, 1 unreadable, 2 calls", out_q)

            rc_h, out_h, _ = self._run_cli(
                ["--conversation-id", parent_id, "--brain-dir", str(brain), "--html"]
            )
            self.assertEqual(rc_h, 0)
            self.assertIn("1 sandbox-skipped", out_h)

    def test_cli_brain_dir_fallback(self):
        fake_home = self.root / "fake_home"
        conv_id = "77777777-7777-7777-7777-777777777777"
        cli_log = (
            fake_home
            / ".gemini"
            / "antigravity-cli"
            / "brain"
            / conv_id
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        write_jsonl(
            cli_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=2000,
                    cache_read_tokens=8000,
                    output_tokens=150,
                )
            ],
        )

        with mock.patch.object(Path, "home", return_value=fake_home):
            rc, out, err = self._run_cli(["--conversation-id", conv_id, "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        data = json.loads(out)
        self.assertEqual(data["turns"], 1)
        self.assertEqual(data["peak_context_tokens"], 10000)

    def test_scratch_and_artifact_writes_exempt_and_rewrites_privacy_safe(self):
        scratch_log = self.root / "scratch_exempt.jsonl"
        write_jsonl(
            scratch_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=5000,
                    cache_read_tokens=15000,
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "/workspace/.gemini/antigravity/brain/abc/scratch/pr.md",
                                "Overwrite": True,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": '"/workspace/.gemini/antigravity/brain/abc/scratch/issue.md"',
                                "Overwrite": '"true"',
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "/workspace/.gemini/antigravity-cli/brain/def/scratch/note.md",
                                "Overwrite": True,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": r"C:\work\.gemini\antigravity-cli\brain\def\scratch\win.md",
                                "Overwrite": True,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "/workspace/artifacts/report.md",
                                "ArtifactMetadata": {"UserFacing": True},
                                "Overwrite": True,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": '"/workspace/artifacts/plan.md"',
                                "ArtifactMetadata": '{"UserFacing": true}',
                                "Overwrite": '"true"',
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "/workspace/.gemini/antigravity/brain/abc/scratch/pr.md",
                                "Overwrite": True,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "/workspace/artifacts/summary.md",
                                "ArtifactMetadata": {},
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "src/canary_new_one.py",
                                "Overwrite": False,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": '"src/canary_new_two.py"',
                                "Overwrite": '"false"',
                            },
                        },
                    ],
                )
            ],
        )

        rc, out, _ = self._run_cli(["--transcript", str(scratch_log), "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["key_tools"]["write_file"], 10)
        self.assertEqual(data["scratch_artifact_writes"], 8)
        self.assertEqual(data["repo_write_rewrites"], 0)
        self.assertFalse(any("write_file" in rec for rec in data["recommendations"]))

        # 3+ non-scratch rewrites (repeated path + stringified/bool Overwrite) trigger rec with zero path leak
        rewrite_log = self.root / "repo_rewrites.jsonl"
        write_jsonl(
            rewrite_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=5000,
                    cache_read_tokens=15000,
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {
                                "Path": '"src/canary_module_alpha.py"',
                                "Overwrite": False,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "src/canary_module_alpha.py",
                                "Overwrite": False,
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": '"src/canary_module_beta.py"',
                                "Overwrite": '"true"',
                            },
                        },
                        {
                            "name": "write_file",
                            "args": {
                                "Path": "src/canary_module_gamma.py",
                                "Overwrite": True,
                            },
                        },
                    ],
                )
            ],
        )

        for flag in ("--json", "--quiet"):
            rc_r, out_r, _ = self._run_cli(["--transcript", str(rewrite_log), flag])
            self.assertEqual(rc_r, 0)
            self.assertNotIn("canary_module_alpha", out_r)
            self.assertNotIn("canary_module_beta", out_r)
            self.assertNotIn("canary_module_gamma", out_r)
            self.assertIn(
                "3 non-scratch write_file rewrites vs 0 edit_file calls", out_r
            )

        rc_rh, out_rh, _ = self._run_cli(["--transcript", str(rewrite_log), "--html"])
        self.assertEqual(rc_rh, 0)
        self.assertNotIn("Action needed", out_rh)
        self.assertNotIn("write_file rewrites", out_rh)

        data_r = json.loads(
            self._run_cli(["--transcript", str(rewrite_log), "--json"])[1]
        )
        self.assertEqual(data_r["repo_write_rewrites"], 3)

    def test_truncation_source_attribution_and_drop_plurality(self):
        trunc_log = self.root / "trunc_sources.jsonl"
        write_jsonl(
            trunc_log,
            [
                planner_step(
                    "2027-01-02T09:00:00Z",
                    input_tokens=5000,
                    cache_read_tokens=15000,
                    tool_calls=[
                        {
                            "name": "run_command",
                            "args": {"CommandLine": "gh pr view 42 --json body"},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": '"gh issue list"'},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": '"/usr/bin/git" diff main'},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": "FOO=1 ps aux"},
                        },
                        {
                            "name": "read_file",
                            "args": {"Path": "src/canary_big_file.py"},
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": '"/opt/custom_corp_tool" --dump'},
                        },
                    ],
                ),
                {
                    "type": "GENERIC",
                    "content": "The tool's output was truncated due to being too long.",
                },
                {
                    "type": "GENERIC",
                    "content": "The tool's output was truncated due to being too long.",
                },
                {
                    "type": "GENERIC",
                    "content": "The tool's output was truncated due to being too long.",
                },
                {
                    "type": "GENERIC",
                    "content": "The tool's output was truncated due to being too long.",
                },
                {
                    "type": "GENERIC",
                    "content": "Partial read (lines 1-10 of 500). Showing bytes 0-46080 of 90000, truncated at the 46080-byte limit.",
                },
                {
                    "type": "GENERIC",
                    "content": "The tool's output was truncated due to being too long.",
                },
            ],
        )

        rc_j, out_j, _ = self._run_cli(["--transcript", str(trunc_log), "--json"])
        self.assertEqual(rc_j, 0)
        data = json.loads(out_j)
        self.assertEqual(data["truncated_steps"], 5)
        self.assertEqual(
            data["truncated_sources"],
            {
                "cmd:gh": 2,
                "cmd:git": 1,
                "cmd:other": 1,
                "cmd:ps": 1,
            },
        )
        self.assertEqual(
            list(data["truncated_sources"].items()),
            [
                ("cmd:gh", 2),
                ("cmd:git", 1),
                ("cmd:other", 1),
                ("cmd:ps", 1),
            ],
        )

        for flag in ("--json", "--quiet"):
            rc_f, out_f, _ = self._run_cli(["--transcript", str(trunc_log), flag])
            self.assertEqual(rc_f, 0)
            self.assertNotIn("custom_corp_tool", out_f)
            self.assertNotIn("canary_big_file", out_f)
            self.assertIn(
                "5 outputs truncated (cmd:gh=2, cmd:git=1, cmd:other=1)", out_f
            )
            self.assertIn("gh ... --json <fields> --jq", out_f)

        rc_fh, out_fh, _ = self._run_cli(["--transcript", str(trunc_log), "--html"])
        self.assertEqual(rc_fh, 0)
        self.assertNotIn("Action needed", out_fh)
        self.assertNotIn("outputs truncated", out_fh)
        self.assertNotIn("gh ... --json", out_fh)

        # Singular 1 drop vs 2 drops in HTML widget
        base_report: dict[str, object] = {
            "turns": 2,
            "user_turns": 1,
            "wall_seconds": 30,
            "fresh_input_tokens": 1000,
            "cache_read_tokens": 9000,
            "output_tokens": 250,
            "peak_context_tokens": 10000,
            "context_samples": [10000, 10000],
            "cache_hit_pct": 90.0,
            "cache_busts": 1,
            "models": ["model-fast-v1"],
            "tool_calls_total": 4,
            "tool_turns": 2,
            "avg_tools_per_turn": 2.0,
            "key_tools": {"invoke_subagent": 0},
            "failed_steps": 0,
            "truncated_steps": 0,
            "subagents": {
                "invoked_ids_found": 0,
                "resolved_count": 0,
                "unreadable_count": 0,
                "fresh_input_tokens": 0,
            },
            "recommendations": [],
        }
        html_one = session_stats.render_html_widget(base_report)
        self.assertIn("(1 drop)", html_one)
        self.assertNotIn("(1 drops)", html_one)

        base_report["cache_busts"] = 2
        html_two = session_stats.render_html_widget(base_report)
        self.assertIn("(2 drops)", html_two)

    def test_false_positive_filters_idle_breaks_non_errors_and_rates(self):
        # 1) >300s USER_INPUT break does not count as cache_bust; mid-turn >300s tool gap does
        idle_log = self.root / "idle_breaks.jsonl"
        write_jsonl(
            idle_log,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Start task",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    input_tokens=15_000,
                    cache_read_tokens=20_000,
                    tool_calls=[{"name": "read_file", "args": {}}],
                ),
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:10:00Z",
                    "content": "Back after break",
                },
                planner_step(
                    "2027-01-02T09:10:05Z",
                    input_tokens=30_000,
                    cache_read_tokens=0,
                    tool_calls=[{"name": "read_file", "args": {}}],
                ),
                {
                    "type": "GENERIC",
                    "created_at": "2027-01-02T09:10:06Z",
                    "exit_code": 0,
                    "content": "ok",
                },
                planner_step(
                    "2027-01-02T09:16:30Z",
                    input_tokens=28_000,
                    cache_read_tokens=0,
                ),
            ],
        )
        rc_idle, out_idle, _ = self._run_cli(["--transcript", str(idle_log), "--json"])
        self.assertEqual(rc_idle, 0)
        data_idle = json.loads(out_idle)
        self.assertEqual(data_idle["cache_busts"], 1)

        # 2) Non-error exits (sandbox probe, gh exit 8, diff/grep/rg exit 1) & rate-gated failures
        cmds = [
            {"name": "run_command", "args": {"CommandLine": "git status"}},
            {"name": "run_command", "args": {"CommandLine": "gh pr checks 10"}},
            {"name": "run_command", "args": {"CommandLine": "diff a.py b.py"}},
            {"name": "run_command", "args": {"CommandLine": "grep foo bar.py"}},
            {"name": "run_command", "args": {"CommandLine": "rg baz src/"}},
        ] + [{"name": "run_command", "args": {"CommandLine": "pytest"}}] * 25
        generics = [
            {
                "type": "GENERIC",
                "exit_code": 1,
                "content": "There were sandbox errors that may or may not be related to the failure.",
            },
            {"type": "GENERIC", "exit_code": 8, "content": "Checks pending"},
            {"type": "GENERIC", "exit_code": 1, "content": "diff found changes"},
            {"type": "GENERIC", "exit_code": 1, "content": "no grep matches"},
            {"type": "GENERIC", "exit_code": 1, "content": "no rg matches"},
            {"type": "GENERIC", "exit_code": 1, "content": "real failure 1"},
            {"type": "GENERIC", "exit_code": 1, "content": "real failure 2"},
            {"type": "GENERIC", "exit_code": 1, "content": "real failure 3"},
        ]
        # 3) SYSTEM_MESSAGE quoting truncation + Partial read do not increment truncated_steps
        rate_log = self.root / "rate_and_filters.jsonl"
        write_jsonl(
            rate_log,
            [
                {
                    "type": "SYSTEM_MESSAGE",
                    "content": "The tool's output was truncated due to being too long.",
                },
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "The tool's output was truncated due to being too long.",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    input_tokens=5_000,
                    cache_read_tokens=15_000,
                    tool_calls=cmds,
                ),
                *generics,
                {
                    "type": "GENERIC",
                    "exit_code": 0,
                    "content": "Partial read (lines 1-50 of 200). Showing bytes 0-46080 of 90000, truncated at the 46080-byte limit.",
                },
            ],
        )
        rc_rate, out_rate, _ = self._run_cli(["--transcript", str(rate_log), "--json"])
        self.assertEqual(rc_rate, 0)
        data_rate = json.loads(out_rate)
        self.assertEqual(data_rate["failed_steps"], 3)
        self.assertEqual(data_rate["truncated_steps"], 0)
        self.assertEqual(data_rate["recommendations"], [])

        # Rewrite ratio > 2x edit_file check (3 rewrites vs 2 edits -> 3 <= 4, no warning)
        recs_ratio = session_stats.build_recommendations(
            {
                "high_ctx_model_switches": 0,
                "cache_busts": 0,
                "tool_turns": 2,
                "avg_tools_per_turn": 2.5,
                "single_tool_turns": 0,
                "max_single_tool_streak": 0,
                "peak_context_tokens": 20_000,
                "key_tools": {
                    "read_file": 2,
                    "edit_file": 2,
                    "write_file": 3,
                    "run_command": 1,
                    "invoke_subagent": 0,
                    "run_workflow": 0,
                },
                "repo_write_rewrites": 3,
                "truncated_steps": 0,
                "failed_steps": 0,
            }
        )
        self.assertEqual(recs_ratio, [])

    def test_plan_execute_model_handoff_exempt_and_unexpected_switches_flagged(self):
        # 1) exit_plan_mode plan->execute at >=50K + USER_INPUT execute->plan return at >=50K (cache_read_tokens=0)
        handoff_log = self.root / "plan_exec_handoff.jsonl"
        write_jsonl(
            handoff_log,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Plan the implementation.",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    model="model-plan-v1",
                    input_tokens=10_000,
                    cache_read_tokens=45_000,
                    tool_calls=[
                        {"name": "read_file", "args": {"Path": "a.py"}},
                        {"name": "exit_plan_mode", "args": {}},
                    ],
                ),
                planner_step(
                    "2027-01-02T09:00:20Z",
                    model="model-exec-v1",
                    input_tokens=56_000,
                    cache_read_tokens=0,
                    tool_calls=[
                        {"name": "edit_file", "args": {"Path": "a.py"}},
                        {"name": "run_command", "args": {"CommandLine": "pytest"}},
                    ],
                ),
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:01:00Z",
                    "content": "Review the next step.",
                },
                planner_step(
                    "2027-01-02T09:01:05Z",
                    model="model-plan-v1",
                    input_tokens=60_000,
                    cache_read_tokens=0,
                    tool_calls=[
                        {"name": "read_file", "args": {"Path": "b.py"}},
                        {"name": "read_file", "args": {"Path": "c.py"}},
                    ],
                ),
            ],
        )
        rc_h, out_h, _ = self._run_cli(["--transcript", str(handoff_log), "--json"])
        self.assertEqual(rc_h, 0)
        data_h = json.loads(out_h)
        self.assertEqual(data_h["high_ctx_model_switches"], 0)
        self.assertEqual(data_h["cache_busts"], 0)
        self.assertEqual(data_h["orchestrator_switches"], 2)
        self.assertEqual(data_h["model_switches"], 2)
        diag_h = "\n".join(data_h["agent_diagnostics"])
        self.assertNotIn("Avoid switching models mid-thread", diag_h)
        self.assertNotIn("KV cache drop", diag_h)

        # 2) Switching to a third unexpected model after USER_INPUT at >=50K still flags high_ctx_model_switches
        third_model_log = self.root / "third_model_switch.jsonl"
        write_jsonl(
            third_model_log,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Plan the implementation.",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    model="model-plan-v1",
                    input_tokens=10_000,
                    cache_read_tokens=45_000,
                    tool_calls=[{"name": "exit_plan_mode", "args": {}}],
                ),
                planner_step(
                    "2027-01-02T09:00:20Z",
                    model="model-exec-v1",
                    input_tokens=56_000,
                    cache_read_tokens=0,
                    tool_calls=[{"name": "edit_file", "args": {"Path": "a.py"}}],
                ),
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:01:00Z",
                    "content": "Continue.",
                },
                planner_step(
                    "2027-01-02T09:01:05Z",
                    model="model-third-v1",
                    input_tokens=60_000,
                    cache_read_tokens=0,
                    tool_calls=[{"name": "read_file", "args": {"Path": "b.py"}}],
                ),
            ],
        )
        rc_t, out_t, _ = self._run_cli(["--transcript", str(third_model_log), "--json"])
        self.assertEqual(rc_t, 0)
        data_t = json.loads(out_t)
        self.assertEqual(data_t["model_switches"], 2)
        self.assertEqual(data_t["orchestrator_switches"], 1)
        self.assertEqual(data_t["high_ctx_model_switches"], 1)
        self.assertIn(
            "Avoid switching models mid-thread past 50K context (1 switch(es) busted KV cache)",
            "\n".join(data_t["agent_diagnostics"]),
        )

        # 3) Unplanned mid-thread model switch at >=50K without exit_plan_mode still flags and emits diagnostic
        unplanned_log = self.root / "unplanned_switch.jsonl"
        write_jsonl(
            unplanned_log,
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2027-01-02T09:00:00Z",
                    "content": "Start work.",
                },
                planner_step(
                    "2027-01-02T09:00:05Z",
                    model="model-plan-v1",
                    input_tokens=10_000,
                    cache_read_tokens=45_000,
                    tool_calls=[{"name": "read_file", "args": {"Path": "a.py"}}],
                ),
                planner_step(
                    "2027-01-02T09:00:20Z",
                    model="model-exec-v1",
                    input_tokens=56_000,
                    cache_read_tokens=0,
                    tool_calls=[{"name": "edit_file", "args": {"Path": "a.py"}}],
                ),
            ],
        )
        rc_u, out_u, _ = self._run_cli(["--transcript", str(unplanned_log), "--json"])
        self.assertEqual(rc_u, 0)
        data_u = json.loads(out_u)
        self.assertEqual(data_u["model_switches"], 1)
        self.assertEqual(data_u["orchestrator_switches"], 0)
        self.assertEqual(data_u["high_ctx_model_switches"], 1)
        self.assertIn(
            "Avoid switching models mid-thread past 50K context (1 switch(es) busted KV cache)",
            "\n".join(data_u["agent_diagnostics"]),
        )


if __name__ == "__main__":
    unittest.main()
