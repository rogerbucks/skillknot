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
                "content": "Partial read (lines 1-22 of 22). Showing bytes 0-46080 of 60456 in this line range, truncated at the 46080-byte limit.",
            },
            {
                "type": "GENERIC",
                "created_at": "2027-01-02T09:04:20Z",
                "exit_code": 2,
                "content": "Output was truncated due to being too long.",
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
        self.assertEqual(data["truncated_steps"], 2)
        self.assertEqual(data["failed_steps"], 3)
        recs = data["recommendations"]
        self.assertEqual(len(recs), 4)
        joined = "\n".join(recs)
        self.assertIn("Avoid switching models mid-thread past 50K context", joined)
        self.assertIn("Low parallel batching", joined)
        self.assertIn("Peak context hit 152K (>=150K)", joined)
        self.assertIn("tool outputs truncated", joined)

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
                    {"name": "write_file", "args": {}},
                    {"name": "write_file", "args": {}},
                    {"name": "write_file", "args": {}},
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
        joined2 = "\n".join(data2["recommendations"])
        self.assertIn("KV cache drop(s)", joined2)
        self.assertIn("8 file reads and 0 subagents", joined2)
        self.assertIn("3 write_file vs 0 edit_file calls", joined2)
        self.assertIn("3 commands exited non-zero", joined2)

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

        # 1-turn transcript -> flat line + No issues flagged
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
        self.assertIn("No issues flagged.", out1)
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
            "recommendations": ['Check "<tag>" & details'],
        }
        escaped_html = session_stats.render_html_widget(crafted_report)
        self.assertNotIn('<script>alert("xss")</script>', escaped_html)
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


if __name__ == "__main__":
    unittest.main()
