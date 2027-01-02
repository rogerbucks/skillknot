#!/usr/bin/env python3
"""Compute compact, privacy-safe session metrics and optimisation hints from an
Antigravity transcript.jsonl file.

Standard library only. Zero network calls. Zero subprocesses. Strictly read-only.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import re
import stat
import sys
from pathlib import Path, PurePosixPath

MAX_TRANSCRIPT_BYTES = 100 * 1024 * 1024
MAX_SUBAGENTS = 50
UTC = datetime.timezone(datetime.timedelta(0))

CONV_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
MODEL_DISALLOWED_RE = re.compile(r"[^A-Za-z0-9._:/-]")
TOOL_DISALLOWED_RE = re.compile(r"[^A-Za-z0-9_.-]")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")

KNOWN_CLIS = frozenset(
    {
        "git",
        "gh",
        "python",
        "python3",
        "node",
        "npm",
        "pnpm",
        "yarn",
        "pytest",
        "ruff",
        "uv",
        "uvx",
        "cargo",
        "go",
        "ps",
        "grep",
        "rg",
        "find",
        "cat",
        "diff",
        "curl",
        "jq",
        "ls",
    }
)

KEY_TOOLS = (
    "read_file",
    "edit_file",
    "write_file",
    "run_command",
    "invoke_subagent",
    "run_workflow",
)


def print_script_report(
    status: str, exit_code: int, summary: str, next_steps: list[str]
) -> None:
    print("\n=== SCRIPT REPORT ===")
    print(f"Status: {status} (exit {exit_code})")
    print(f"Summary: {summary}")
    print("Consider next:")
    for step in next_steps:
        print(f"- {step}")


def validate_conversation_id(conv_id: str) -> str:
    if (
        not isinstance(conv_id, str)
        or ".." in conv_id
        or "/" in conv_id
        or "\\" in conv_id
        or not CONV_ID_RE.fullmatch(conv_id)
    ):
        raise ValueError("Invalid conversation ID format.")
    return conv_id


def validate_no_traversal(raw_path: str, label: str) -> Path:
    path = Path(raw_path)
    if ".." in path.parts:
        raise ValueError(f"Refusing parent traversal ('..') in {label}.")
    return path


def ensure_no_symlinks(path: Path, label: str) -> None:
    skip_darwin_roots = (
        {Path("/var"), Path("/tmp"), Path("/etc")}
        if sys.platform == "darwin"
        else set()
    )
    for candidate in (path, *path.parents):
        if candidate in skip_darwin_roots:
            continue
        if candidate.is_symlink():
            raise ValueError(f"Refusing symlink in {label}: {candidate.name}")


def ensure_no_symlink_chain(base_dir: Path, rel_parts: tuple[str, ...]) -> Path:
    ensure_no_symlinks(base_dir, "brain directory")
    cur = base_dir
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink path component: {part}")
    return cur


def check_regular_file(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Refusing symlink transcript file.")
    try:
        st = path.lstat()
    except FileNotFoundError as exc:
        raise FileNotFoundError("Transcript file not found.") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ValueError("Refusing symlink transcript file.")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Transcript path is not a regular file.")
    if st.st_size > MAX_TRANSCRIPT_BYTES:
        raise ValueError(
            f"Transcript exceeds size limit ({MAX_TRANSCRIPT_BYTES} bytes)."
        )


def parse_iso_timestamp(value: object) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def safe_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, value)


def sanitize_token(value: object, disallowed_re: re.Pattern[str]) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = disallowed_re.sub("", value.strip())[:64]
    return cleaned or None


def unwrap_arg(val: object) -> object:
    """Decode stringified JSON scalars (or strip outer quotes) without crashing."""
    if not isinstance(val, str):
        return val
    cur: object = val
    for _ in range(2):
        if not isinstance(cur, str):
            break
        s = cur.strip()
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            try:
                cur = json.loads(s)
                continue
            except (json.JSONDecodeError, ValueError):
                if s.count('"') == 2:
                    return s[1:-1]
                return cur
        break
    return cur


def _classify_command_bucket(raw_cmd: object) -> str:
    cmd = unwrap_arg(raw_cmd)
    if not isinstance(cmd, str):
        return "cmd:other"
    tok = ""
    for candidate in cmd.strip().split():
        stripped = candidate.strip("\"'")
        if not stripped or ENV_ASSIGN_RE.match(stripped):
            continue
        tok = stripped
        break
    if not tok:
        return "cmd:other"
    name = PurePosixPath(tok.replace("\\", "/")).name.lower()
    if name == "python":
        name = "python3"
    if name in KNOWN_CLIS:
        return f"cmd:{name}"
    return "cmd:other"


def parse_transcript_file(
    path: Path,
    parent_conv_id: str | None = None,
    collect_subagents: bool = True,
) -> tuple[dict[str, object], list[str]]:
    check_regular_file(path)

    turns = 0
    user_turns = 0
    first_ts: datetime.datetime | None = None
    last_ts: datetime.datetime | None = None
    prev_ts: datetime.datetime | None = None
    idle_gaps_over_5m = 0
    user_idle_resumed = False

    fresh_input_tokens = 0
    cache_read_tokens = 0
    output_tokens = 0
    peak_context_tokens = 0
    final_context_tokens = 0
    context_history: list[int] = []

    models: list[str] = []
    models_seen: set[str] = set()
    prev_model: str | None = None
    plan_model: str | None = None
    prev_turn_exited_plan = False
    had_user_input_since_prev_turn = False
    model_switches = 0
    orchestrator_switches = 0
    high_ctx_model_switches = 0
    prev_ctx: int | None = None
    cache_busts = 0

    tool_calls_total = 0
    tool_turns = 0
    single_tool_turns = 0
    current_single_streak = 0
    max_single_tool_streak = 0
    key_tools = {name: 0 for name in KEY_TOOLS}
    scratch_artifact_writes = 0
    repo_write_rewrites = 0
    seen_write_hashes: set[str] = set()
    pending_tool_buckets: list[str] = []
    generic_idx = 0
    truncated_sources: dict[str, int] = {}

    failed_steps = 0
    truncated_steps = 0
    blank_lines = 0
    malformed_lines = 0

    subagent_ids: list[str] = []
    subagent_seen: set[str] = set()
    expecting_subagent_result = False

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                blank_lines += 1
                continue
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                malformed_lines += 1
                continue
            if not isinstance(obj, dict):
                malformed_lines += 1
                continue

            ts = parse_iso_timestamp(obj.get("created_at"))
            step_gap_over_5m = False
            if ts is not None:
                if first_ts is None:
                    first_ts = ts
                last_ts = ts
                if prev_ts is not None and (ts - prev_ts).total_seconds() > 300:
                    idle_gaps_over_5m += 1
                    step_gap_over_5m = True
                prev_ts = ts

            content = obj.get("content")
            step_type = obj.get("type")
            if step_type == "USER_INPUT":
                user_turns += 1
                had_user_input_since_prev_turn = True
                if step_gap_over_5m:
                    user_idle_resumed = True
            elif step_type == "PLANNER_RESPONSE":
                turns += 1
                in_tok = safe_int(obj.get("input_tokens"))
                cache_tok = safe_int(obj.get("cache_read_tokens"))
                out_tok = safe_int(obj.get("output_tokens"))
                ctx_tok = in_tok + cache_tok

                fresh_input_tokens += in_tok
                cache_read_tokens += cache_tok
                output_tokens += out_tok
                peak_context_tokens = max(peak_context_tokens, ctx_tok)
                final_context_tokens = ctx_tok
                context_history.append(ctx_tok)

                cur_model = sanitize_token(obj.get("model"), MODEL_DISALLOWED_RE)
                is_plan_exec_handoff = False
                if cur_model is not None:
                    if cur_model not in models_seen:
                        models_seen.add(cur_model)
                        models.append(cur_model)
                    if prev_model is not None and cur_model != prev_model:
                        is_plan_exec_handoff = prev_turn_exited_plan or (
                            plan_model is not None
                            and had_user_input_since_prev_turn
                            and cur_model == plan_model
                        )
                        model_switches += 1
                        if is_plan_exec_handoff:
                            orchestrator_switches += 1
                        elif prev_ctx is not None and prev_ctx >= 50_000:
                            high_ctx_model_switches += 1
                    prev_model = cur_model

                if (
                    not user_idle_resumed
                    and not is_plan_exec_handoff
                    and prev_ctx is not None
                    and prev_ctx >= 10_000
                    and (
                        (cache_tok == 0 and in_tok >= 10_000)
                        or (cache_tok < prev_ctx * 0.25 and in_tok > prev_ctx * 0.5)
                    )
                ):
                    cache_busts += 1
                user_idle_resumed = False
                had_user_input_since_prev_turn = False
                prev_turn_exited_plan = False
                prev_ctx = ctx_tok

                raw_calls = obj.get("tool_calls")
                calls = (
                    [tc for tc in raw_calls if isinstance(tc, dict)]
                    if isinstance(raw_calls, list)
                    else []
                )
                n_calls = len(calls)
                tool_calls_total += n_calls
                called_invoke_subagent = False
                pending_tool_buckets = []
                generic_idx = 0
                for tc in calls:
                    tname = sanitize_token(tc.get("name"), TOOL_DISALLOWED_RE)
                    if tname in key_tools:
                        key_tools[tname] += 1
                    if tname == "invoke_subagent":
                        called_invoke_subagent = True
                    if tname == "exit_plan_mode":
                        prev_turn_exited_plan = True
                        if cur_model is not None:
                            plan_model = cur_model
                    raw_args = tc.get("args")
                    args = raw_args if isinstance(raw_args, dict) else {}
                    if tname == "write_file":
                        raw_path = unwrap_arg(args.get("Path"))
                        norm_path = (
                            raw_path.replace("\\", "/").strip()
                            if isinstance(raw_path, str)
                            else ""
                        )
                        art_meta = (
                            unwrap_arg(args.get("ArtifactMetadata"))
                            if "ArtifactMetadata" in args
                            else None
                        )
                        is_artifact = "ArtifactMetadata" in args and art_meta not in (
                            None,
                            "null",
                        )
                        is_brain = (
                            "/.gemini/antigravity/brain/" in norm_path
                            or "/.gemini/antigravity-cli/brain/" in norm_path
                        )
                        if is_artifact or is_brain:
                            scratch_artifact_writes += 1
                        else:
                            overwrite_val = unwrap_arg(args.get("Overwrite"))
                            is_overwrite = overwrite_val is True or (
                                isinstance(overwrite_val, str)
                                and overwrite_val.strip().lower() == "true"
                            )
                            path_hash = (
                                hashlib.sha256(norm_path.encode("utf-8")).hexdigest()
                                if norm_path
                                else None
                            )
                            is_repeat = (
                                path_hash is not None and path_hash in seen_write_hashes
                            )
                            if is_repeat or is_overwrite:
                                repo_write_rewrites += 1
                            if path_hash is not None:
                                seen_write_hashes.add(path_hash)
                    if tname == "read_file":
                        pending_tool_buckets.append("read_file")
                    elif tname == "run_command":
                        pending_tool_buckets.append(
                            _classify_command_bucket(args.get("CommandLine"))
                        )
                    elif tname in KEY_TOOLS:
                        pending_tool_buckets.append(tname)
                    else:
                        pending_tool_buckets.append("tool:other")

                if n_calls >= 1:
                    tool_turns += 1
                    if n_calls == 1:
                        single_tool_turns += 1
                        current_single_streak += 1
                        max_single_tool_streak = max(
                            max_single_tool_streak, current_single_streak
                        )
                    else:
                        current_single_streak = 0
                else:
                    current_single_streak = 0

                expecting_subagent_result = called_invoke_subagent
            else:
                if step_type == "GENERIC":
                    if generic_idx < len(pending_tool_buckets):
                        bucket = pending_tool_buckets[generic_idx]
                    else:
                        bucket = "tool:other"
                    generic_idx += 1

                    exit_code = obj.get("exit_code")
                    if (
                        isinstance(exit_code, int)
                        and not isinstance(exit_code, bool)
                        and exit_code != 0
                    ):
                        is_sandbox_probe = (
                            isinstance(content, str)
                            and "There were sandbox errors that may or may not be related to the failure"
                            in content
                        )
                        is_gh_pending = bucket == "cmd:gh" and exit_code == 8
                        is_search_diff_miss = (
                            bucket in ("cmd:diff", "cmd:grep", "cmd:rg")
                            and exit_code == 1
                        )
                        if not (
                            is_sandbox_probe or is_gh_pending or is_search_diff_miss
                        ):
                            failed_steps += 1

                    if (
                        isinstance(content, str)
                        and "The tool's output was truncated due to being too long"
                        in content
                    ):
                        truncated_steps += 1
                        truncated_sources[bucket] = truncated_sources.get(bucket, 0) + 1
                if (
                    collect_subagents
                    and expecting_subagent_result
                    and isinstance(content, str)
                    and (
                        "Created the following subagent:" in content
                        or '"conversationId"' in content
                    )
                    and len(subagent_ids) < MAX_SUBAGENTS
                ):
                    for uid in UUID_RE.findall(content):
                        if uid != parent_conv_id and uid not in subagent_seen:
                            subagent_seen.add(uid)
                            subagent_ids.append(uid)
                            if len(subagent_ids) >= MAX_SUBAGENTS:
                                break

    wall_seconds = (
        round(max(0.0, (last_ts - first_ts).total_seconds()))
        if (first_ts is not None and last_ts is not None)
        else 0
    )
    total_in = fresh_input_tokens + cache_read_tokens
    cache_hit_pct = (
        round(100.0 * cache_read_tokens / total_in, 1) if total_in > 0 else 0.0
    )
    avg_tools_per_turn = (
        round(tool_calls_total / tool_turns, 2) if tool_turns > 0 else 0.0
    )

    sorted_truncated_sources = dict(
        sorted(truncated_sources.items(), key=lambda item: (-item[1], item[0]))
    )

    metrics: dict[str, object] = {
        "turns": turns,
        "user_turns": user_turns,
        "wall_seconds": wall_seconds,
        "idle_gaps_over_5m": idle_gaps_over_5m,
        "fresh_input_tokens": fresh_input_tokens,
        "cache_read_tokens": cache_read_tokens,
        "output_tokens": output_tokens,
        "peak_context_tokens": peak_context_tokens,
        "final_context_tokens": final_context_tokens,
        "context_samples": [val for _, val in _downsample_history(context_history, 24)],
        "cache_hit_pct": cache_hit_pct,
        "models": models,
        "model_switches": model_switches,
        "orchestrator_switches": orchestrator_switches,
        "high_ctx_model_switches": high_ctx_model_switches,
        "cache_busts": cache_busts,
        "tool_calls_total": tool_calls_total,
        "tool_turns": tool_turns,
        "avg_tools_per_turn": avg_tools_per_turn,
        "single_tool_turns": single_tool_turns,
        "max_single_tool_streak": max_single_tool_streak,
        "key_tools": key_tools,
        "scratch_artifact_writes": scratch_artifact_writes,
        "repo_write_rewrites": repo_write_rewrites,
        "failed_steps": failed_steps,
        "truncated_steps": truncated_steps,
        "truncated_sources": sorted_truncated_sources,
        "blank_lines": blank_lines,
        "malformed_lines": malformed_lines,
    }
    return metrics, subagent_ids


def build_audience_recommendations(
    stats: dict[str, object],
) -> tuple[list[str], list[str]]:
    user_actions: list[str] = []
    agent_diagnostics: list[str] = []

    peak_ctx = int(stats["peak_context_tokens"])
    peak_k = round(peak_ctx / 1000)
    if peak_ctx >= 150_000:
        user_actions.append(
            f"Context reached {peak_k}K (>=150K ceiling) — compact (/compact) or start a fresh conversation after this handoff."
        )

    high_sw = int(stats["high_ctx_model_switches"])
    cache_busts = int(stats["cache_busts"])
    if high_sw > 0:
        agent_diagnostics.append(
            f"Avoid switching models mid-thread past 50K context ({high_sw} switch(es) busted KV cache); delegate to a subagent or fresh thread instead."
        )
    elif cache_busts > 0:
        agent_diagnostics.append(
            f"{cache_busts} mid-turn KV cache drop(s) re-sent uncached context; keep active tool loops continuous and avoid switching endpoints mid-thread."
        )

    tool_turns = int(stats["tool_turns"])
    avg_tools = float(stats["avg_tools_per_turn"])
    single_turns = int(stats["single_tool_turns"])
    max_streak = int(stats["max_single_tool_streak"])
    if tool_turns >= 5 and (avg_tools < 1.35 or max_streak >= 5):
        agent_diagnostics.append(
            f"Low parallel batching ({avg_tools:.1f} tools/turn, {single_turns}/{tool_turns} single-tool turns); batch independent reads, searches, and shell checks in one turn."
        )

    key_tools = stats["key_tools"]
    assert isinstance(key_tools, dict)
    reads = int(key_tools["read_file"])
    subs = int(key_tools["invoke_subagent"])
    if peak_ctx >= 100_000 or (reads >= 8 and subs == 0):
        read_label = "file read" if reads == 1 else "file reads"
        sub_label = "subagent" if subs == 1 else "subagents"
        agent_diagnostics.append(
            f"Main thread reached {peak_k}K peak context with {reads} {read_label} and {subs} {sub_label}; delegate >3-file discovery or test loops to lightweight subagents."
        )

    truncated = int(stats["truncated_steps"])
    tool_calls_total = int(stats.get("tool_calls_total", 0))
    if truncated >= 5 or (
        truncated >= 3 and truncated / max(1, tool_calls_total) >= 0.10
    ):
        raw_sources = stats.get("truncated_sources")
        src_dict = raw_sources if isinstance(raw_sources, dict) else {}
        top_items = sorted(
            ((str(k), int(v)) for k, v in src_dict.items() if int(v) > 0),
            key=lambda item: (-item[1], item[0]),
        )[:3]
        if top_items:
            top_src = ", ".join(f"{k}={v}" for k, v in top_items)
            agent_diagnostics.append(
                f"{truncated} outputs truncated ({top_src}); cap noisy calls (e.g. gh ... --json <fields> --jq, git diff --stat, ps/grep | cut -c 1-200, or line-ranged read_file)."
            )
        else:
            agent_diagnostics.append(
                f"{truncated} outputs truncated; cap noisy calls (e.g. gh ... --json <fields> --jq, git diff --stat, ps/grep | cut -c 1-200, or line-ranged read_file)."
            )

    repo_rewrites = int(stats.get("repo_write_rewrites", 0))
    edits = int(key_tools["edit_file"])
    if repo_rewrites >= 3 and repo_rewrites > edits * 2:
        agent_diagnostics.append(
            f"{repo_rewrites} non-scratch write_file rewrites vs {edits} edit_file calls; prefer targeted edit_file changes on existing files."
        )

    failed = int(stats["failed_steps"])
    run_cmds = int(key_tools.get("run_command", 0))
    if failed >= 3 and failed / max(1, run_cmds) >= 0.15:
        agent_diagnostics.append(
            f"{failed} commands exited non-zero; isolate unsandboxed git/network commands and check flags upfront to avoid retry turns."
        )

    return user_actions, agent_diagnostics[:4]


def build_recommendations(stats: dict[str, object]) -> list[str]:
    user_actions, agent_diagnostics = build_audience_recommendations(stats)
    return (user_actions + agent_diagnostics)[:4]


def _path_exists_safe(path: Path) -> bool:
    try:
        return path.is_symlink() or path.exists()
    except OSError:
        return False


def resolve_brain_dir(conv_id: str, brain_dir_arg: str | None) -> Path:
    if brain_dir_arg is not None:
        return validate_no_traversal(brain_dir_arg, "brain directory")
    home = Path.home()
    primary_brain = home / ".gemini" / "antigravity" / "brain"
    cli_brain = home / ".gemini" / "antigravity-cli" / "brain"
    if _path_exists_safe(primary_brain / conv_id) or not _path_exists_safe(
        cli_brain / conv_id
    ):
        return primary_brain
    return cli_brain


def resolve_inputs(
    transcript_arg: str | None,
    conversation_id: str | None,
    brain_dir_arg: str | None,
) -> tuple[Path, Path | None, str | None]:
    if conversation_id is not None:
        conv_id = validate_conversation_id(conversation_id)
        brain_dir = resolve_brain_dir(conv_id, brain_dir_arg)
        transcript_path = ensure_no_symlink_chain(
            brain_dir, (conv_id, ".system_generated", "logs", "transcript.jsonl")
        )
        return transcript_path, brain_dir, conv_id

    assert transcript_arg is not None
    transcript_path = validate_no_traversal(transcript_arg, "transcript path")
    ensure_no_symlinks(transcript_path, "transcript path")

    inferred_brain: Path | None = None
    inferred_conv_id: str | None = None
    if brain_dir_arg is not None:
        inferred_brain = validate_no_traversal(brain_dir_arg, "brain directory")
        ensure_no_symlinks(inferred_brain, "brain directory")

    if (
        transcript_path.name == "transcript.jsonl"
        and transcript_path.parent.name == "logs"
        and transcript_path.parent.parent.name == ".system_generated"
    ):
        conv_dir = transcript_path.parent.parent.parent
        candidate_id = conv_dir.name
        candidate_brain = conv_dir.parent
        if ".." not in candidate_id and CONV_ID_RE.fullmatch(candidate_id) is not None:
            ensure_no_symlink_chain(
                candidate_brain,
                (candidate_id, ".system_generated", "logs", "transcript.jsonl"),
            )
            inferred_conv_id = candidate_id
            if inferred_brain is None:
                inferred_brain = candidate_brain

    return transcript_path, inferred_brain, inferred_conv_id


def rollup_subagents(brain_dir: Path | None, subagent_ids: list[str]) -> dict[str, int]:
    resolved = 0
    unreadable = 0
    turns = 0
    fresh_in = 0
    cache_read = 0
    output_tok = 0

    if brain_dir is not None and subagent_ids:
        for uid in subagent_ids:
            try:
                validate_conversation_id(uid)
                sub_path = ensure_no_symlink_chain(
                    brain_dir, (uid, ".system_generated", "logs", "transcript.jsonl")
                )
                if not sub_path.exists():
                    continue
                sub_metrics, _ = parse_transcript_file(
                    sub_path, parent_conv_id=uid, collect_subagents=False
                )
            except FileNotFoundError:
                continue
            except (PermissionError, OSError, ValueError):
                unreadable += 1
                continue
            resolved += 1
            turns += int(sub_metrics["turns"])
            fresh_in += int(sub_metrics["fresh_input_tokens"])
            cache_read += int(sub_metrics["cache_read_tokens"])
            output_tok += int(sub_metrics["output_tokens"])

    return {
        "invoked_ids_found": len(subagent_ids),
        "resolved_count": resolved,
        "unreadable_count": unreadable,
        "turns": turns,
        "fresh_input_tokens": fresh_in,
        "cache_read_tokens": cache_read,
        "output_tokens": output_tok,
    }


def collect_session_stats(
    transcript_arg: str | None,
    conversation_id: str | None,
    brain_dir_arg: str | None,
) -> dict[str, object]:
    transcript_path, brain_dir, conv_id = resolve_inputs(
        transcript_arg, conversation_id, brain_dir_arg
    )
    metrics, subagent_ids = parse_transcript_file(
        transcript_path, parent_conv_id=conv_id, collect_subagents=True
    )
    subagents = rollup_subagents(brain_dir, subagent_ids)
    user_actions, agent_diagnostics = build_audience_recommendations(metrics)
    result = dict(metrics)
    result["subagents"] = subagents
    result["user_actions"] = user_actions
    result["agent_diagnostics"] = agent_diagnostics
    result["recommendations"] = (user_actions + agent_diagnostics)[:4]
    return result


build_report = collect_session_stats


def fmt_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        mins, secs = divmod(seconds, 60)
        return f"{mins}m" if secs == 0 else f"{mins}m{secs:02d}s"
    hours, rem = divmod(seconds, 3600)
    mins = rem // 60
    return f"{hours}h{mins:02d}m"


def fmt_tokens(count: int) -> str:
    if count < 1000:
        return str(count)
    if count < 1_000_000:
        if count >= 10_000:
            return f"{round(count / 1000)}K"
        return f"{count / 1000:.1f}K"
    return f"{count / 1_000_000:.2f}M"


def format_compact_text(stats: dict[str, object]) -> str:
    models = stats["models"]
    assert isinstance(models, list)
    models_str = ", ".join(str(m) for m in models) if models else "none"
    key_tools = stats["key_tools"]
    assert isinstance(key_tools, dict)
    sub = stats["subagents"]
    assert isinstance(sub, dict)
    recs = stats["recommendations"]
    assert isinstance(recs, list)

    lines = [
        (
            f"Run stats: {stats['turns']} turns ({fmt_duration(int(stats['wall_seconds']))}) "
            f"| peak ctx {fmt_tokens(int(stats['peak_context_tokens']))} "
            f"| in {fmt_tokens(int(stats['fresh_input_tokens']))} + cache {fmt_tokens(int(stats['cache_read_tokens']))} "
            f"({stats['cache_hit_pct']}% hit) "
            f"| out {fmt_tokens(int(stats['output_tokens']))} | models: {models_str}"
        ),
        (
            f"Tools: {stats['tool_calls_total']} calls across {stats['tool_turns']} tool turns "
            f"({float(stats['avg_tools_per_turn']):.1f}/turn) "
            f"| read={key_tools['read_file']} edit={key_tools['edit_file']} "
            f"write={key_tools['write_file']} cmd={key_tools['run_command']} "
            f"subagent={key_tools['invoke_subagent']} "
            f"| failed={stats['failed_steps']} truncated={stats['truncated_steps']}"
        ),
    ]
    invoked = int(key_tools["invoke_subagent"])
    found = int(sub["invoked_ids_found"])
    resolved = int(sub["resolved_count"])
    unreadable = int(sub.get("unreadable_count", 0))
    if invoked > 0 or found > 0 or resolved > 0 or unreadable > 0:
        call_label = "call" if invoked == 1 else "calls"
        unreadable_note = f", {unreadable} unreadable" if unreadable > 0 else ""
        lines.append(
            f"Subagents ({resolved}/{found} logs{unreadable_note}, {invoked} {call_label}): {sub['turns']} turns "
            f"| in {fmt_tokens(int(sub['fresh_input_tokens']))} + cache {fmt_tokens(int(sub['cache_read_tokens']))} "
            f"| out {fmt_tokens(int(sub['output_tokens']))}"
        )
    turns = int(stats["turns"])
    total_in = int(stats["fresh_input_tokens"]) + int(stats["cache_read_tokens"])
    raw_user_actions = stats.get("user_actions")
    raw_agent_diags = stats.get("agent_diagnostics")
    user_actions = (
        [str(item) for item in raw_user_actions]
        if isinstance(raw_user_actions, list)
        else []
    )
    agent_diagnostics = (
        [str(item) for item in raw_agent_diags]
        if isinstance(raw_agent_diags, list)
        else []
    )
    if turns == 0 or total_in == 0:
        lines.append("User actions:")
        lines.append("- Insufficient transcript token data to evaluate session health.")
    elif not user_actions and not agent_diagnostics:
        lines.append("Status: No issues flagged.")
    else:
        if user_actions:
            lines.append("User actions:")
            for item in user_actions:
                lines.append(f"- {item}")
        if agent_diagnostics:
            lines.append("Agent diagnostics:")
            for item in agent_diagnostics:
                lines.append(f"- {item}")
    return "\n".join(lines)


def _downsample_history(history: list[int], limit: int = 24) -> list[tuple[int, int]]:
    n = len(history)
    if n <= limit:
        return list(enumerate(history))
    max_idx = max(range(n), key=lambda idx: history[idx])
    indices = {round(k * (n - 1) / (limit - 1)) for k in range(limit)}
    indices.update((0, max_idx, n - 1))
    if len(indices) > limit:
        protected = {0, max_idx, n - 1}
        removable = [idx for idx in sorted(indices) if idx not in protected]
        for idx in removable[: len(indices) - limit]:
            indices.discard(idx)
    return [(idx, history[idx]) for idx in sorted(indices)]


def render_html_widget(report: dict[str, object]) -> str:
    esc = lambda val: html.escape(str(val), quote=True)
    turns = int(report["turns"])
    duration = esc(fmt_duration(int(report["wall_seconds"])))
    peak = int(report["peak_context_tokens"])
    peak_fmt = esc(fmt_tokens(peak))
    peak_var = (
        "--error"
        if peak >= 150_000
        else ("--warning" if peak >= 75_000 else "--success")
    )
    peak_pct = min(100.0, round(100.0 * peak / 150_000, 1))

    hit = float(report["cache_hit_pct"])
    cache_busts = int(report["cache_busts"])
    drop_label = "drop" if cache_busts == 1 else "drops"
    hit_var = (
        "--success"
        if (hit >= 80 and cache_busts == 0)
        else ("--error" if (turns >= 3 and hit < 50) else "--warning")
    )
    hit_pct = min(100.0, max(0.0, hit))
    raw_models = report["models"]
    models_str = (
        ", ".join(str(m) for m in raw_models)
        if isinstance(raw_models, list) and raw_models
        else "none"
    )
    models_esc = esc(models_str)

    in_fmt = esc(fmt_tokens(int(report["fresh_input_tokens"])))
    cache_fmt = esc(fmt_tokens(int(report["cache_read_tokens"])))
    out_fmt = esc(fmt_tokens(int(report["output_tokens"])))
    key_tools = report["key_tools"]
    assert isinstance(key_tools, dict)
    sub = report["subagents"]
    assert isinstance(sub, dict)
    found = int(sub["invoked_ids_found"])
    resolved = int(sub["resolved_count"])
    unreadable = int(sub.get("unreadable_count", 0))
    invoked_calls = int(key_tools["invoke_subagent"])
    if found > 0 or invoked_calls > 0:
        sub_in_fmt = fmt_tokens(int(sub["fresh_input_tokens"]))
        skip_note = f", {unreadable} sandbox-skipped" if unreadable > 0 else ""
        tok_sub = esc(f"+{resolved}/{found} subagent logs ({sub_in_fmt} in{skip_note})")
    else:
        tok_sub = esc(f"{int(report['user_turns'])} user turns")

    avg = float(report["avg_tools_per_turn"])
    total_calls = int(report["tool_calls_total"])
    tool_turns = int(report["tool_turns"])
    avg_var = "--success" if avg >= 1.5 else "--warning"
    avg_pct = min(100.0, round(100.0 * avg / 3.0, 1))
    failed = int(report["failed_steps"])
    truncated = int(report["truncated_steps"])

    raw_hist = report.get("context_samples")
    history = (
        [
            max(0, int(v))
            for v in raw_hist
            if isinstance(v, int) and not isinstance(v, bool)
        ]
        if isinstance(raw_hist, list)
        else []
    )
    y_max = max(160_000, peak)

    def map_y(val: int) -> float:
        return round(58.0 - 50.0 * (min(val, y_max) / y_max), 1)

    y_150 = map_y(150_000)
    y_75 = map_y(75_000)
    if not history:
        series_svg = ""
    elif len(history) == 1:
        y0 = map_y(history[0])
        series_svg = f'<polyline fill="none" stroke="var(--chart-1)" stroke-width="2" points="0,{y0} 360,{y0}" /><circle cx="360" cy="{y0}" r="3.5" fill="var({peak_var})" />'
    else:
        sampled = _downsample_history(history, 24)
        total_len = len(sampled)
        coords = [
            (round(360.0 * idx / (total_len - 1), 1), map_y(val))
            for idx, (_, val) in enumerate(sampled)
        ]
        pts = " ".join(f"{x},{y}" for x, y in coords)
        last_x, last_y = coords[-1]
        series_svg = f'<polyline fill="none" stroke="var(--chart-1)" stroke-width="2" points="{pts}" /><circle cx="{last_x}" cy="{last_y}" r="3.5" fill="var({peak_var})" />'

    raw_user_actions = report.get("user_actions")
    total_in = int(report["fresh_input_tokens"]) + int(report["cache_read_tokens"])
    if isinstance(raw_user_actions, list) and raw_user_actions:
        items = [str(r) for r in raw_user_actions]
    elif turns == 0 or total_in == 0:
        items = ["Insufficient transcript token data to evaluate session health."]
    else:
        items = []

    sparkline_class = ' class="sec"' if items else ""
    opt_block = (
        [
            "    <div>",
            '      <div class="muted" style="font-weight:600">Action needed</div>',
            f"      <ul>{''.join(f'<li>{esc(item)}</li>' for item in items)}</ul>",
            "    </div>",
        ]
        if items
        else []
    )

    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="en">',
            "<head>",
            '  <meta charset="utf-8" />',
            "  <style>",
            "    body{margin:0;padding:0;background:transparent;color:var(--foreground);font-size:12px;line-height:1.4;-webkit-font-smoothing:antialiased}",
            "    .wrap{padding:8px 0;min-width:0;display:grid;gap:10px}",
            "    .sec{padding-bottom:10px;border-bottom:1px solid var(--card-border)}",
            "    .cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}",
            "    @media(min-width:520px){.cards{grid-template-columns:repeat(4,minmax(0,1fr))}}",
            "    .card{min-width:0;display:grid;gap:3px;align-content:start}",
            "    .muted{color:var(--muted-foreground)}.val{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-weight:600;font-variant-numeric:tabular-nums}",
            "    .dot{display:inline-block;width:8px;height:8px;border-radius:9999px;margin-right:6px}.lbl{display:flex;align-items:center}",
            "    .bar{height:6px;width:100%;border-radius:4px;background:var(--card);overflow:hidden}.bar>div{height:100%}",
            "    .trunc{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.hdr{display:flex;justify-content:space-between;align-items:center;margin-bottom:4px}",
            "    svg{width:100%;height:64px;display:block;overflow:visible}ul{margin:4px 0 0;padding-left:16px;display:grid;gap:3px}",
            "  </style>",
            "</head>",
            "<body>",
            '  <div class="wrap">',
            '    <div class="sec cards">',
            '      <div class="card">',
            f'        <div class="lbl muted"><span class="dot" style="background:var({peak_var})"></span>Peak Context</div>',
            f'        <div class="val">{peak_fmt} / 150K</div>',
            f'        <div class="bar"><div style="width:{peak_pct}%;background:var({peak_var})"></div></div>',
            f'        <div class="muted">{turns} turns · {duration}</div>',
            "      </div>",
            '      <div class="card">',
            '        <div class="muted">KV Cache Hit</div>',
            f'        <div class="val">{esc(hit)}% ({cache_busts} {drop_label})</div>',
            f'        <div class="bar"><div style="width:{hit_pct}%;background:var({hit_var})"></div></div>',
            f'        <div class="muted trunc" title="{models_esc}">models: {models_esc}</div>',
            "      </div>",
            '      <div class="card">',
            '        <div class="muted">Tokens (In / Out)</div>',
            f'        <div class="val">{in_fmt} + {cache_fmt} cache / {out_fmt}</div>',
            f'        <div class="muted">{tok_sub}</div>',
            "      </div>",
            '      <div class="card">',
            '        <div class="muted">Batching &amp; Health</div>',
            f'        <div class="val">{avg:.1f} tools/turn ({total_calls}/{tool_turns})</div>',
            f'        <div class="bar"><div style="width:{avg_pct}%;background:var({avg_var})"></div></div>',
            f'        <div class="muted">{failed} failed · {truncated} truncated</div>',
            "      </div>",
            "    </div>",
            f"    <div{sparkline_class}>",
            '      <div class="hdr"><span style="font-weight:600">Context trajectory</span><span class="muted">75K nudge · 150K ceiling</span></div>',
            '      <svg viewBox="0 0 360 64" role="img" aria-label="Context tokens across turns">',
            f'        <line x1="0" y1="{y_150}" x2="360" y2="{y_150}" stroke="var(--error)" stroke-width="1" stroke-dasharray="3 3" opacity="0.65" /><text x="358" y="{max(10.0, round(y_150 - 2.0, 1))}" text-anchor="end" font-size="12" fill="var(--muted-foreground)">150K</text>',
            f'        <line x1="0" y1="{y_75}" x2="360" y2="{y_75}" stroke="var(--warning)" stroke-width="1" stroke-dasharray="3 3" opacity="0.65" /><text x="358" y="{max(10.0, round(y_75 - 2.0, 1))}" text-anchor="end" font-size="12" fill="var(--muted-foreground)">75K</text>',
            f"        {series_svg}",
            "      </svg>",
            "    </div>",
            *opt_block,
            "  </div>",
            "</body>",
            "</html>",
        ]
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Summarize Antigravity transcript session stats and optimisation hints."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--transcript",
        help="Path to an Antigravity transcript.jsonl file.",
    )
    source.add_argument(
        "--conversation-id",
        help="Antigravity conversation ID under --brain-dir.",
    )
    parser.add_argument(
        "--brain-dir",
        default=None,
        help="Optional Antigravity brain directory override.",
    )
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument(
        "--json",
        action="store_true",
        help="Emit compact JSON only.",
    )
    fmt.add_argument(
        "--html",
        action="store_true",
        help="Emit a self-contained Antigravity Generative UI HTML widget.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Emit compact plain-text stats without the SCRIPT REPORT footer.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        stats = collect_session_stats(
            args.transcript, args.conversation_id, args.brain_dir
        )
        if args.json:
            print(json.dumps(stats, separators=(",", ":"), ensure_ascii=False))
            return 0
        if args.html:
            print(render_html_widget(stats))
            return 0
        print(format_compact_text(stats))
        if not args.quiet:
            recs = stats["recommendations"]
            assert isinstance(recs, list)
            summary = (
                f"turns={stats['turns']}, peak_ctx={stats['peak_context_tokens']}, "
                f"cache_hit={stats['cache_hit_pct']}%, recs={len(recs)}"
            )
            turns = int(stats["turns"])
            total_in = int(stats["fresh_input_tokens"]) + int(
                stats["cache_read_tokens"]
            )
            if recs:
                next_steps = list(recs)
            elif turns == 0 or total_in == 0:
                next_steps = [
                    "Insufficient transcript token data to evaluate session health."
                ]
            else:
                next_steps = ["Include this compact stats block in the handoff report."]
            print_script_report("OK", 0, summary, next_steps)
        return 0
    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(
                json.dumps({"status": "FAIL", "error": str(exc)}),
                file=sys.stderr,
            )
        elif not args.quiet and not args.html:
            print_script_report(
                "FAIL",
                1,
                f"session_stats failed: {exc}",
                ["Check the conversation ID or transcript path and retry."],
            )
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
