#!/usr/bin/env python3
"""Deterministic, strictly read-only handoff preflight receipt.

Checks git repository/worktree dirty state (using ``--no-optional-locks``,
``-c core.fsmonitor=false``, ``--untracked-files=all``, and NUL-delimited
``-z`` paths), stashes, unpushed ahead/behind counts on the checked-out ``HEAD``
(via remote upstream tracking verified with ``rev-parse --symbolic-full-name @{u}``
or ``for-each-ref`` / ``rev-list --not --remotes``), untracked test/temp files
(with tracked-file reference checks), scratch files, and optional in-process
session_stats metrics, with error messages sanitized to omit home and full
repository paths.

Standard library only. Zero network calls. Strictly read-only (writes no files).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import session_stats

MAX_FILES_LIST = 25
MAX_THROWAWAY_CANDIDATES = 50
MAX_SCRATCH_FILES = 30
THROWAWAY_PATTERNS = (
    "test_*",
    "*_test.*",
    "*.tmp",
    "*.bak",
    "scratch*",
    "tmp_*",
)


def _run_git(
    repo_dir: Path, args: tuple[str, ...], timeout: int = 5
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "-C",
            str(repo_dir),
            *args,
        ],
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _safe_error_message(exc: BaseException) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        cmd = exc.cmd
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git" and "-C" in cmd:
            c_idx = cmd.index("-C")
            if c_idx + 2 < len(cmd):
                return f"git {cmd[c_idx + 2]} timed out after {exc.timeout}s"
        return f"command timed out after {exc.timeout}s"
    if isinstance(exc, OSError):
        label = exc.strerror or type(exc).__name__
        if exc.filename:
            return f"{label}: {Path(str(exc.filename)).name}"
        return label
    msg = str(exc)
    if "/" in msg or "\\" in msg:
        return f"{type(exc).__name__}: operation failed"
    return msg or type(exc).__name__


def _validate_dir(
    raw_path: str, label: str, *, allow_missing: bool = False
) -> tuple[Path, bool]:
    path = session_stats.validate_no_traversal(raw_path, label)
    session_stats.ensure_no_symlinks(path, label)
    if not path.exists():
        if allow_missing:
            return path, False
        raise FileNotFoundError(f"{label} directory not found: {path.name}")
    if not path.is_dir():
        raise ValueError(f"{label} is not a directory: {path.name}")
    return path, True


def _is_throwaway_name(rel_path: str) -> bool:
    basename = PurePosixPath(rel_path).name.lower()
    return any(fnmatch.fnmatch(basename, pat) for pat in THROWAWAY_PATTERNS)


def _parse_porcelain_v2(
    stdout: str,
) -> tuple[str | None, str | None, bool, int, int, set[str], list[str]]:
    branch: str | None = None
    branch_oid: str | None = None
    has_ab = False
    ahead = 0
    behind = 0
    modified: set[str] = set()
    untracked: list[str] = []

    tokens = stdout.split("\0")
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        idx += 1
        if not token:
            continue
        if token.startswith("# branch.oid "):
            branch_oid = token[len("# branch.oid ") :].strip() or None
        elif token.startswith("# branch.head "):
            branch = token[len("# branch.head ") :].strip() or None
        elif token.startswith("# branch.ab "):
            has_ab = True
            parts = token[len("# branch.ab ") :].split()
            for part in parts:
                if part.startswith("+"):
                    try:
                        ahead = max(0, int(part[1:]))
                    except ValueError:
                        ahead = 0
                elif part.startswith("-"):
                    try:
                        behind = max(0, int(part[1:]))
                    except ValueError:
                        behind = 0
        elif token.startswith("1 "):
            fields = token.split(" ", 8)
            if len(fields) == 9:
                modified.add(fields[8])
        elif token.startswith("2 "):
            fields = token.split(" ", 9)
            if len(fields) == 10:
                modified.add(fields[9])
            idx += 1
        elif token.startswith("u "):
            fields = token.split(" ", 10)
            if len(fields) == 11:
                modified.add(fields[10])
        elif token.startswith("? "):
            untracked.append(token[2:])

    return branch, branch_oid, has_ab, ahead, behind, modified, untracked


def _find_throwaway_candidates(
    repo_dir: Path,
    repo_name: str,
    scope: str,
    untracked_all: list[str],
    has_tracked: bool,
) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    for rel_path in sorted(untracked_all):
        if not _is_throwaway_name(rel_path):
            continue
        basename = PurePosixPath(rel_path).name
        referenced: bool | str = False
        if has_tracked and basename:
            try:
                grep_proc = _run_git(
                    repo_dir,
                    ("grep", "-F", "-l", "--", basename),
                    timeout=3,
                )
            except subprocess.TimeoutExpired:
                referenced = "unknown"
            else:
                if grep_proc.returncode == 0:
                    referenced = bool(grep_proc.stdout.strip())
                elif grep_proc.returncode == 1:
                    referenced = False
                else:
                    referenced = "unknown"
        candidates.append(
            {
                "repo": repo_name,
                "scope": scope,
                "path": rel_path,
                "referenced_by_tracked": referenced,
            }
        )
        if len(candidates) >= MAX_THROWAWAY_CANDIDATES:
            break
    return candidates


def inspect_git_dir(
    raw_path: str, label: str, scope: str, *, allow_missing: bool = False
) -> tuple[dict[str, object], list[dict[str, object]]]:
    repo_dir, exists = _validate_dir(raw_path, label, allow_missing=allow_missing)
    repo_name = repo_dir.name or label
    if not exists:
        return (
            {
                "name": repo_name,
                "exists": False,
                "branch": None,
                "dirty_count": 0,
                "modified_count": 0,
                "untracked_count": 0,
                "files_truncated": False,
                "modified_files": [],
                "untracked_files": [],
                "stash_count": 0,
                "ahead": 0,
                "behind": 0,
            },
            [],
        )

    status_proc = _run_git(
        repo_dir,
        ("status", "--porcelain=v2", "--branch", "--untracked-files=all", "-z"),
    )
    if status_proc.returncode != 0:
        raise RuntimeError(f"git status failed for {repo_name}.")
    (
        branch,
        branch_oid,
        has_ab,
        parsed_ahead,
        parsed_behind,
        modified_set,
        untracked_all,
    ) = _parse_porcelain_v2(status_proc.stdout)

    remote_tracking_ab = False
    if has_ab:
        up_proc = _run_git(repo_dir, ("rev-parse", "--symbolic-full-name", "@{u}"))
        remote_tracking_ab = (
            up_proc.returncode == 0
            and up_proc.stdout.strip().startswith("refs/remotes/")
        )

    ahead: int | str
    behind: int | str
    if remote_tracking_ab:
        ahead = parsed_ahead
        behind = parsed_behind
    elif branch_oid == "(initial)":
        ahead = 0
        behind = 0
    else:
        refs_proc = _run_git(repo_dir, ("for-each-ref", "--count=1", "refs/remotes"))
        if refs_proc.returncode == 0 and refs_proc.stdout.strip():
            rev_proc = _run_git(
                repo_dir, ("rev-list", "--count", "HEAD", "--not", "--remotes")
            )
            if rev_proc.returncode == 0:
                try:
                    ahead = max(0, int(rev_proc.stdout.strip()))
                except ValueError:
                    ahead = "unknown"
            else:
                ahead = "unknown"
            behind = "unknown"
        else:
            ahead = "unknown"
            behind = "unknown"

    stash_count: int | str
    try:
        stash_proc = _run_git(repo_dir, ("stash", "list"))
    except subprocess.TimeoutExpired:
        stash_count = "unknown"
    else:
        if stash_proc.returncode == 0:
            stash_count = sum(
                1 for line in stash_proc.stdout.splitlines() if line.strip()
            )
        else:
            stash_count = "unknown"

    ls_proc = _run_git(repo_dir, ("ls-files", "-z"))
    has_tracked = ls_proc.returncode == 0 and bool(ls_proc.stdout)

    modified_sorted = sorted(modified_set)
    untracked_sorted = sorted(untracked_all)
    dirty_count = len(modified_sorted) + len(untracked_sorted)

    candidates = _find_throwaway_candidates(
        repo_dir, repo_name, scope, untracked_sorted, has_tracked
    )
    summary: dict[str, object] = {
        "name": repo_name,
        "exists": True,
        "branch": branch,
        "dirty_count": dirty_count,
        "modified_count": len(modified_sorted),
        "untracked_count": len(untracked_sorted),
        "files_truncated": (
            len(modified_sorted) > MAX_FILES_LIST
            or len(untracked_sorted) > MAX_FILES_LIST
        ),
        "modified_files": modified_sorted[:MAX_FILES_LIST],
        "untracked_files": untracked_sorted[:MAX_FILES_LIST],
        "stash_count": stash_count,
        "ahead": ahead,
        "behind": behind,
    }
    return summary, candidates


def collect_scratch_files(
    conversation_id: str | None, brain_dir_arg: str | None
) -> list[str]:
    if conversation_id is None:
        return []
    conv_id = session_stats.validate_conversation_id(conversation_id)
    brain_dir = session_stats.resolve_brain_dir(conv_id, brain_dir_arg)
    scratch_dir = session_stats.ensure_no_symlink_chain(brain_dir, (conv_id, "scratch"))
    if not scratch_dir.exists():
        return []
    if not scratch_dir.is_dir():
        raise ValueError("Scratch path is not a directory.")

    found: list[str] = []
    for root, dirs, files in os.walk(scratch_dir, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted(d for d in dirs if not (root_path / d).is_symlink())
        for fname in sorted(files):
            fpath = root_path / fname
            if fpath.is_symlink():
                continue
            found.append(fpath.relative_to(scratch_dir).as_posix())
            if len(found) >= MAX_SCRATCH_FILES:
                return found
    return found


def _build_main_summary(stats: dict[str, object]) -> dict[str, object]:
    excluded = {"subagents", "user_actions", "agent_diagnostics", "recommendations"}
    return {k: v for k, v in stats.items() if k not in excluded}


def _item_needs_save(item: dict[str, object]) -> bool:
    if not item.get("exists", True):
        return False
    dirty_count = item.get("dirty_count", 0)
    stash_count = item.get("stash_count", 0)
    ahead = item.get("ahead", 0)
    return (
        (isinstance(dirty_count, int) and dirty_count > 0)
        or stash_count == "unknown"
        or (isinstance(stash_count, int) and stash_count > 0)
        or ahead == "unknown"
        or (isinstance(ahead, int) and ahead > 0)
    )


def collect_handoff_receipt(
    *,
    repos: list[str],
    worktree: str | None,
    conversation_id: str | None,
    brain_dir: str | None,
    transcript: str | None,
) -> dict[str, object]:
    if not repos and worktree is None:
        raise ValueError("At least one --repo or --worktree is required.")

    repo_summaries: list[dict[str, object]] = []
    throwaway_candidates: list[dict[str, object]] = []

    for raw_repo in repos:
        summary, candidates = inspect_git_dir(
            raw_repo, "repo", "repo", allow_missing=False
        )
        repo_summaries.append(summary)
        for item in candidates:
            if len(throwaway_candidates) >= MAX_THROWAWAY_CANDIDATES:
                break
            throwaway_candidates.append(item)

    worktree_summary: dict[str, object] | None = None
    if worktree is not None:
        wt_summary, wt_candidates = inspect_git_dir(
            worktree, "worktree", "worktree", allow_missing=True
        )
        worktree_summary = wt_summary
        for item in wt_candidates:
            if len(throwaway_candidates) >= MAX_THROWAWAY_CANDIDATES:
                break
            throwaway_candidates.append(item)

    if brain_dir is not None:
        bd = session_stats.validate_no_traversal(brain_dir, "brain directory")
        session_stats.ensure_no_symlinks(bd, "brain directory")
    if conversation_id is not None:
        session_stats.validate_conversation_id(conversation_id)
    if transcript is not None:
        tp = session_stats.validate_no_traversal(transcript, "transcript path")
        session_stats.ensure_no_symlinks(tp, "transcript path")

    scratch_files = collect_scratch_files(conversation_id, brain_dir)

    stats_result: dict[str, object] | None = None
    stats_error: str | None = None
    if conversation_id is not None or transcript is not None:
        try:
            raw_stats = session_stats.build_report(
                transcript, conversation_id, brain_dir
            )
            stats_result = dict(raw_stats)
            stats_result["main"] = _build_main_summary(raw_stats)
        except (FileNotFoundError, PermissionError, OSError, ValueError) as exc:
            stats_error = _safe_error_message(exc)

    needs_save = any(_item_needs_save(r) for r in repo_summaries) or (
        worktree_summary is not None and _item_needs_save(worktree_summary)
    )

    return {
        "repos": repo_summaries,
        "worktree": worktree_summary,
        "throwaway_candidates": throwaway_candidates,
        "scratch_files": scratch_files,
        "session_stats": stats_result,
        "stats_error": stats_error,
        "needs_save": needs_save,
    }


def _format_git_line(prefix: str, item: dict[str, object]) -> str:
    if not item["exists"]:
        return f"{prefix}: {item['name']} (not present)"
    mod_files = item["modified_files"]
    untracked_files = item["untracked_files"]
    mod_count = item.get(
        "modified_count", len(mod_files) if isinstance(mod_files, list) else 0
    )
    untracked_count = item.get(
        "untracked_count",
        len(untracked_files) if isinstance(untracked_files, list) else 0,
    )
    trunc = " [list truncated]" if item.get("files_truncated") else ""
    return (
        f"{prefix}: {item['name']} [{item['branch'] or 'unknown'}] "
        f"| dirty={item['dirty_count']} (mod={mod_count}, "
        f"untracked={untracked_count}){trunc} "
        f"| ahead={item['ahead']} behind={item['behind']} stash={item['stash_count']}"
    )


def format_compact_text(receipt: dict[str, object]) -> str:
    lines: list[str] = []
    repos = receipt["repos"]
    assert isinstance(repos, list)
    for repo in repos:
        assert isinstance(repo, dict)
        lines.append(_format_git_line("Repo", repo))

    worktree = receipt["worktree"]
    if isinstance(worktree, dict):
        lines.append(_format_git_line("Worktree", worktree))

    candidates = receipt["throwaway_candidates"]
    assert isinstance(candidates, list)
    if candidates:
        lines.append(
            f"Untracked test/temp files ({len(candidates)} — check whether this session created each as a temporary file):"
        )
        for cand in candidates[:10]:
            assert isinstance(cand, dict)
            ref_status = cand["referenced_by_tracked"]
            if ref_status == "unknown":
                ref_label = "reference status unknown"
            elif ref_status is True:
                ref_label = "referenced"
            else:
                ref_label = "unreferenced"
            lines.append(
                f"- {cand['repo']}/{cand['path']} ({cand['scope']}, {ref_label})"
            )

    scratch = receipt["scratch_files"]
    assert isinstance(scratch, list)
    if scratch:
        lines.append(
            f"Scratch files ({len(scratch)}): {', '.join(str(s) for s in scratch[:10])}"
        )

    stats = receipt["session_stats"]
    if isinstance(stats, dict):
        lines.append(session_stats.format_compact_text(stats))
    elif receipt["stats_error"]:
        lines.append(f"Session stats unavailable: {receipt['stats_error']}")

    lines.append(f"Needs save: {'yes' if receipt['needs_save'] else 'no'}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a deterministic, read-only handoff preflight receipt."
    )
    parser.add_argument(
        "--repo",
        action="append",
        default=[],
        help="Git repository path to inspect (repeatable).",
    )
    parser.add_argument(
        "--worktree",
        default=None,
        help="Optional sibling git worktree path for this session.",
    )
    parser.add_argument(
        "--conversation-id",
        default=None,
        help="Optional Antigravity conversation ID for scratch and session stats.",
    )
    parser.add_argument(
        "--brain-dir",
        default=None,
        help="Optional Antigravity brain directory override.",
    )
    parser.add_argument(
        "--transcript",
        default=None,
        help="Optional transcript.jsonl path override for session stats.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON only.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Emit compact plain-text summary without the SCRIPT REPORT footer.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        receipt = collect_handoff_receipt(
            repos=args.repo,
            worktree=args.worktree,
            conversation_id=args.conversation_id,
            brain_dir=args.brain_dir,
            transcript=args.transcript,
        )
        if args.json:
            print(json.dumps(receipt, separators=(",", ":"), ensure_ascii=False))
            return 0
        print(format_compact_text(receipt))
        if not args.quiet:
            repos = receipt["repos"]
            assert isinstance(repos, list)
            candidates = receipt["throwaway_candidates"]
            assert isinstance(candidates, list)
            next_steps: list[str] = []
            if receipt["needs_save"]:
                next_steps.append(
                    "Sweep in-scope changes, verify, and complete save/PR handoff."
                )
            else:
                next_steps.append(
                    "Verify chat items are swept to disk and finish close-out."
                )
            if candidates:
                next_steps.append(
                    f"Check whether this session created the {len(candidates)} untracked test/temp file(s) as temporary files in Step 5."
                )
            summary = (
                f"repos={len(repos)}, needs_save={receipt['needs_save']}, "
                f"untracked_test_temp={len(candidates)}"
            )
            session_stats.print_script_report("OK", 0, summary, next_steps)
        return 0
    except Exception as exc:  # noqa: BLE001
        safe_err = _safe_error_message(exc)
        if args.json:
            print(
                json.dumps({"status": "FAIL", "error": safe_err}),
                file=sys.stderr,
            )
        elif not args.quiet:
            session_stats.print_script_report(
                "FAIL",
                1,
                f"handoff_check failed: {safe_err}",
                ["Check the repo, worktree, or conversation arguments and retry."],
            )
        else:
            print(f"error: {safe_err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
