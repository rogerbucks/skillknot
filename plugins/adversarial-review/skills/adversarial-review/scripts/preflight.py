#!/usr/bin/env python3
"""Deterministic pre-scan and privacy-tier classifier for adversarial-review.

Standard library only. Zero network or subprocess calls. Read-only on inputs (writes only one
receipt file of paths and hashes when --receipt is given). Never prints secret or PII values.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import _common
from _common import MISSING_DEFAULT_TERMS_MSG

DEFAULT_MAX_LINES = 500
DEFAULT_MAX_CHARS = 25_000
DEFAULT_MAX_PROMPT_CHARS = 6_000
DEFAULT_MAX_SOURCE_LINES = 350
DEFAULT_MAX_FUNC_LINES = 100
OVERLAY_FILE = Path.home() / ".config" / "skillknot" / "adversarial-review.md"
RECEIPT_DIR = Path.home() / ".local" / "state" / "skillknot" / "receipts"
PROVIDERS_RE = re.compile(r"(?im)^[-*\s]*approved-providers:\s*(.+)$")
CLOUD_TIERS = ("tier2_trusted", "tier3_public")
HOT_PATH_NAMES = frozenset(
    {"SKILL.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules"}
)
SOURCE_SUFFIXES = frozenset(
    {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".rs", ".go", ".swift", ".rb"}
    | {".java", ".kt", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".php", ".sh"}
)
TEST_DIR_PARTS = frozenset({"test", "tests", "__tests__", "evals", "fixtures"})
REDACTABLE_CATS = ("au_tfn", "payment_card", "bsb", "bank_account", "blocked_term")
TIER_NEXT_NOTES = {
    "BLOCKED_HIDDEN_CHARS": "Halt: high-severity hidden Unicode or control characters found; inspect locally and get human approval.",
    "NEEDS_SENSITIVITY": "No pattern found, which proves nothing. State --sensitivity private (health/family/ID/finance/legal) or --sensitivity general.",
    "NEEDS_PROVIDER": "Ask owner if this provider may see the data; re-run with --provider NAME --owner-approved (or add `approved-providers: NAME` in ~/.config/skillknot/adversarial-review.md).",
    "BLOCKED_PUBLIC_LEAK": "Remove or redact the flagged leak categories before sending to a public repository or open provider.",
    "BLOCKED_CONFIG": "Stop and inspect the `error` field first (e.g., a bad --terms-file path or empty list with --require-terms); report the error to the user and ask whether to fix access or allow a run outside the command sandbox.",
    "tier1_local": "Route strictly to the local loopback inference runner (omlx_review.py) and never send raw text to cloud.",
    "tier1_redactable": "Review locally via omlx_review.py or run redact.py first to promote a scrubbed copy to tier2_trusted.",
    "tier3_public": "No known leak pattern found; run the isolated reviewer thread.",
}
LIMIT_KEYS = (
    ("max_lines", "--max-lines", DEFAULT_MAX_LINES),
    ("max_chars", "--max-chars", DEFAULT_MAX_CHARS),
    ("max_prompt_chars", "--max-prompt-chars", DEFAULT_MAX_PROMPT_CHARS),
    ("max_source_lines", "--max-source-lines", DEFAULT_MAX_SOURCE_LINES),
    ("max_func_lines", "--max-func-lines", DEFAULT_MAX_FUNC_LINES),
)


def _load_approved_providers() -> tuple[list[str], str | None]:
    """Read `approved-providers: a, b` from the personal overlay without silencing I/O errors."""
    try:
        raw = OVERLAY_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], None
    except (OSError, UnicodeDecodeError) as exc:
        msg = f"Cannot read overlay file ({OVERLAY_FILE.name}): {getattr(exc, 'strerror', None) or exc}"
        return [], msg
    match = PROVIDERS_RE.search(raw)
    if not match:
        return [], None
    return [p.strip().lower() for p in match.group(1).split(",") if p.strip()], None


def approved_providers() -> list[str]:
    """Read `approved-providers: a, b` from the personal overlay, if present."""
    return _load_approved_providers()[0]


def write_receipt(payload: dict[str, Any], provider: str | None) -> str:
    """Save cleared paths and hashes only, for review_gate.py to verify."""
    receipt_id = uuid.uuid4().hex
    body = {
        "createdAt": time.time(),
        "tier": payload["overallTier"],
        "provider": provider,
        "files": [
            {"path": str(Path(i["path"]).resolve()), "sha256": i["sha256"]}
            for i in payload["files"]
            if i["tier"] in CLOUD_TIERS
        ],
    }
    _common.write_private_file(
        RECEIPT_DIR / f"{receipt_id}.json", json.dumps(body) + "\n"
    )
    return receipt_id


def _iter_targets(raw_paths: list[str]) -> tuple[list[Path], list[dict[str, str]]]:
    """Return regular files to scan and everything requested that cannot be scanned."""
    files: list[Path] = []
    unscanned: list[dict[str, str]] = []

    def skip(path: Path | str, reason: str, source: str) -> None:
        unscanned.append({"path": str(path), "reason": reason, "source": source})

    for raw in raw_paths:
        target = Path(raw)
        if target.is_symlink():
            skip(target, "symlink", "argument")
        elif target.is_file():
            files.append(target)
        elif target.is_dir():
            before = len(files) + len(unscanned)
            for base, dirs, names in os.walk(
                target,
                onerror=lambda e: skip(
                    e.filename or "?", "unreadable_folder", "folder"
                ),
            ):
                for d in sorted(dirs):
                    c = Path(base) / d
                    if c.is_symlink():
                        skip(c, "symlink", "folder")
                    elif d in _common.SKIP_DIR_NAMES:
                        skip(c, "skipped_folder", "tooling")
                dirs[:] = sorted(d for d in dirs if d not in _common.SKIP_DIR_NAMES)
                for n in sorted(names):
                    c = Path(base) / n
                    files.append(c) if not c.is_symlink() and c.is_file() else skip(
                        c,
                        "symlink" if c.is_symlink() else "not_a_regular_file",
                        "folder",
                    )
            if len(files) + len(unscanned) == before:
                skip(target, "empty_folder", "argument")
        else:
            skip(target, "missing" if not target.exists() else "not_a_file", "argument")
    return files, unscanned


def _is_test_or_fixture(path: Path) -> bool:
    name = path.name.lower()
    if name.startswith("test_") or name.endswith(("_test.py", "_test.go", "_test.rs")):
        return True
    return (
        ".test." in name
        or ".spec." in name
        or any(p.lower() in TEST_DIR_PARTS for p in path.parts)
    )


def _path_categories(path: Path) -> dict[str, int]:
    cats: dict[str, int] = {}
    if _common.is_credential_path(path):
        cats["credential_path"] = 1
    elif _common.is_private_path(path):
        cats["private_path_marker"] = 1
    if _common.is_voice_path(path):
        cats["voice_profile_path"] = 1
    return cats


def _collect_categories(
    path: Path, text: str, terms: list[str], public_repo: bool
) -> tuple[dict[str, int], dict[str, Any]]:
    categories = _path_categories(path)
    hidden = _common.scan_hidden_unicode(text, strict=False)
    if hidden["count"]:
        categories["hidden_unicode"] = hidden["count"]
    detectors = (
        ("raw_credential_pattern", _common.find_secret_matches(text)),
        ("personal_record", _common.PERSONAL_RECORD_RE.findall(text)),
        ("au_tfn", _common.find_tfn_matches(text)),
        ("payment_card", _common.find_card_matches(text)),
        ("bsb", _common.find_bsb_matches(text)),
        ("bank_account", _common.find_account_matches(text)),
        ("email", _common.EMAIL_RE.findall(text)),
        ("phone", _common.PHONE_RE.findall(text)),
        ("local_path", _common.HOME_PATH_RE.findall(text)),
        ("blocked_term", _common.find_blocked_terms(text, terms)),
    )
    for key, hits in detectors:
        if hits:
            categories[key] = len(hits)
    if public_repo:
        non_public = len(_common.NON_PUBLIC_MARKERS.findall(text))
        if non_public:
            categories["non_public_marker"] = non_public
    return categories, hidden


def _ai_advisories(
    path: Path, text: str, lines: int, chars: int, limits: dict[str, int]
) -> list[str]:
    adv = (
        [f"oversized_lines:{lines}>{limits['max_lines']}"]
        if lines > limits["max_lines"]
        else []
    )
    if chars > limits["max_chars"]:
        adv.append(f"oversized_chars:{chars}>{limits['max_chars']}")
    is_hot = path.name in HOT_PATH_NAMES or (
        path.suffix.lower() == ".md" and path.parent.name in {"agents", "rules"}
    )
    if is_hot and chars > limits["max_prompt_chars"]:
        adv.append(f"ai_prompt_bloat:{chars}>{limits['max_prompt_chars']}")
    suffix = path.suffix.lower()
    if suffix in SOURCE_SUFFIXES and not _is_test_or_fixture(path):
        if lines > limits["max_source_lines"]:
            adv.append(f"ai_source_size:{lines}>{limits['max_source_lines']}")
        if suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None
            if tree is not None:
                fn_types = (ast.FunctionDef, ast.AsyncFunctionDef)
                funcs = [
                    n
                    for n in ast.walk(tree)
                    if isinstance(n, fn_types) and getattr(n, "end_lineno", None)
                ]
                for node in sorted(funcs, key=lambda n: (n.lineno, n.col_offset)):
                    span = int(node.end_lineno) - node.lineno + 1
                    if span > limits["max_func_lines"]:
                        adv.append(
                            f"ai_long_function:L{node.lineno}:{span}>{limits['max_func_lines']}"
                        )
    return adv


def scan_file(
    path: Path, *, terms: list[str], public_repo: bool = False, **limits: int
) -> dict[str, Any]:
    """Classify one file without echoing any sensitive content."""

    def unscanned(reason: str) -> dict[str, Any]:
        return {
            "path": str(path),
            "tier": "BLOCKED_UNSCANNED",
            "categories": _path_categories(path),
            "advisories": [reason],
            "hiddenMaxSeverity": "none",
            "hiddenBlocking": False,
        }

    if _common.is_probably_binary(path):
        return unscanned("binary")
    try:
        data = path.read_bytes()
        text = io.StringIO(data.decode("utf-8"), newline=None).read()
    except (OSError, UnicodeDecodeError):
        return unscanned("unreadable_or_non_utf8")

    cats, hidden = _collect_categories(path, text, terms, public_repo)
    lines, chars = len(text.splitlines()), len(text)
    resolved_limits = {k: limits.get(k, dflt) for k, _, dflt in LIMIT_KEYS}
    adv = _ai_advisories(path, text, lines, chars, resolved_limits)
    if hidden["blocking"]:
        tier = "BLOCKED_HIDDEN_CHARS"
    elif public_repo:
        tier = (
            "BLOCKED_PUBLIC_LEAK"
            if any(k != "hidden_unicode" for k in cats)
            else "tier3_public"
        )
    elif any(
        k in cats
        for k in (
            "credential_path",
            "raw_credential_pattern",
            "private_path_marker",
            "personal_record",
        )
    ):
        tier = "tier1_local"
    elif any(k in cats for k in REDACTABLE_CATS):
        tier = "tier1_redactable"
    else:
        tier = "tier2_trusted"
    return {
        "path": str(path),
        "tier": tier,
        "sha256": hashlib.sha256(data).hexdigest(),
        "lineCount": lines,
        "charCount": chars,
        "estimatedTokens": (chars + 3) // 4 if chars else 0,
        "categories": cats,
        "advisories": adv,
        "hiddenMaxSeverity": hidden["maxSeverity"],
        "hiddenBlocking": hidden["blocking"],
    }


def _resolve_overall(
    scanned: list[dict[str, Any]],
    must_stop: bool,
    public_repo: bool,
    sensitivity: str | None,
    receipt: bool,
    provider: str | None,
    owner_approved: bool,
) -> tuple[str, int, str | None]:
    tiers = {r["tier"] for r in scanned}
    if "BLOCKED_HIDDEN_CHARS" in tiers:
        return "BLOCKED_HIDDEN_CHARS", 2, None
    if must_stop:
        return "BLOCKED_UNSCANNED", 2, None
    if "BLOCKED_PUBLIC_LEAK" in tiers:
        return "BLOCKED_PUBLIC_LEAK", 1, None
    if "tier1_local" in tiers or sensitivity == "private":
        return "tier1_local", 0, None
    if "tier1_redactable" in tiers:
        return "tier1_redactable", 0, None
    if public_repo:
        return "tier3_public", 0, None
    if sensitivity is None:
        return "NEEDS_SENSITIVITY", 1, None
    if not receipt or (provider and owner_approved):
        return "tier2_trusted", 0, None
    providers, overlay_err = _load_approved_providers()
    if overlay_err:
        return "BLOCKED_CONFIG", 2, overlay_err
    if provider and provider.lower() in providers:
        return "tier2_trusted", 0, None
    return "NEEDS_PROVIDER", 1, None


def run_preflight(
    raw_paths: list[str],
    *,
    public_repo: bool = False,
    sensitivity: str | None = None,
    exclude_unscanned: bool = False,
    receipt: bool = False,
    provider: str | None = None,
    owner_approved: bool = False,
    terms_file: str | None = None,
    require_terms: bool = False,
    **limits: int,
) -> tuple[dict[str, Any], int]:
    """Run deterministic preflight across paths and return (result, exit_code)."""
    terms, terms_err = _common.load_blocked_terms(terms_file)
    if (terms_err and (require_terms or terms_err != MISSING_DEFAULT_TERMS_MSG)) or (
        require_terms and not terms
    ):
        err = terms_err or "No blocked terms loaded and --require-terms was set."
        return {
            "overallTier": "BLOCKED_CONFIG",
            "error": err,
            "blockedTermsLoaded": 0,
            "files": [],
        }, 2

    files, unscanned = _iter_targets(raw_paths)
    scan_kw = {k: limits.get(k, dflt) for k, _, dflt in LIMIT_KEYS}
    results = [
        scan_file(p, terms=terms, public_repo=public_repo, **scan_kw) for p in files
    ]
    named = {str(Path(raw)) for raw in raw_paths}
    for r in results:
        if r["tier"] == "BLOCKED_UNSCANNED":
            src = "argument" if r["path"] in named else "folder"
            unscanned.append(
                {"path": r["path"], "reason": r["advisories"][0], "source": src}
            )
    scanned = [r for r in results if r["tier"] != "BLOCKED_UNSCANNED"]
    must_stop = not scanned or any(
        u["source"] == "argument" or (u["source"] == "folder" and not exclude_unscanned)
        for u in unscanned
    )
    overall, exit_code, config_err = _resolve_overall(
        scanned, must_stop, public_repo, sensitivity, receipt, provider, owner_approved
    )
    has_creds = any(
        "credential_path" in r["categories"]
        or "raw_credential_pattern" in r["categories"]
        for r in results
    )
    payload: dict[str, Any] = {
        "overallTier": overall,
        "publicRepo": public_repo,
        "sensitivity": "public" if public_repo else sensitivity,
        "filesScanned": len(scanned),
        "totalEstimatedTokens": sum(i.get("estimatedTokens", 0) for i in scanned),
        "unscanned": unscanned,
        "blockedTermsLoaded": len(terms),
        "hasLooseCredentialFiles": has_creds,
        "warnings": [terms_err] if terms_err else [],
        "files": results,
    }
    if config_err:
        payload["error"] = config_err
    if receipt and overall in CLOUD_TIERS:
        try:
            payload["receipt"] = write_receipt(payload, provider)
        except OSError as exc:
            payload["overallTier"] = "BLOCKED_CONFIG"
            payload["error"] = (
                f"Cannot write receipt ({RECEIPT_DIR.name}): {exc.strerror or exc}"
            )
            exit_code = 2
    return payload, exit_code


def _consider_next(payload: dict[str, Any]) -> list[str]:
    overall = payload["overallTier"]
    notes: list[str] = []
    if payload.get("hasLooseCredentialFiles"):
        notes.append(
            "Static secrets/keys detected; move static secrets into a password manager."
        )
    if overall == "BLOCKED_UNSCANNED":
        notes.append(
            "Stop: requested input unread (`unscanned`); fix path or extract text locally."
        )
        if any(u["source"] == "folder" for u in payload["unscanned"]):
            notes.append(
                "For folders with images, use --exclude-unscanned and send none listed."
            )
    else:
        fallback = "Run isolated read-only reviewer on a vetted tier2_trusted provider."
        notes.append(TIER_NEXT_NOTES.get(overall, fallback))
    advs = [a for f in payload.get("files", []) for a in f.get("advisories", [])]
    if any(
        a.startswith(
            ("ai_prompt_bloat:", "ai_source_size:", "ai_long_function:", "oversized_")
        )
        for a in advs
    ):
        notes.append(
            "Oversized source files/functions or hot-path prompts inflate full-file token reads "
            "and degrade AI middle-of-file comprehension; split cohesively or use lazy references/ "
            "(avoid micro-file scatter)."
        )
    if payload.get("receipt"):
        notes.append(f"Start adversarial-reviewer with: Receipt: {payload['receipt']}")
    if payload.get("unscanned") and not overall.startswith("BLOCKED"):
        notes.append("Send none of the files or folders listed under `unscanned`.")
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic preflight scan and tier classifier."
    )
    parser.add_argument("paths", nargs="+", help="Files or directories to scan")
    parser.add_argument("--sensitivity", choices=("private", "general"), default=None)
    parser.add_argument("--provider", default=None)
    parser.add_argument("--terms-file", default=None)
    for flag in (
        "--public-repo",
        "--exclude-unscanned",
        "--receipt",
        "--owner-approved",
    ) + ("--require-terms", "--json", "--quiet"):
        parser.add_argument(flag, action="store_true")
    for _, flag, dflt in LIMIT_KEYS:
        parser.add_argument(flag, type=int, default=dflt)
    args = parser.parse_args(argv)
    suppress = bool(args.json or args.quiet)
    try:
        opts = {
            k: v for k, v in vars(args).items() if k not in {"paths", "json", "quiet"}
        }
        payload, exit_code = run_preflight(args.paths, **opts)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"overallTier": "FAIL", "error": str(exc)}, indent=2))
        _common.print_script_report(
            "FAIL",
            2,
            f"Preflight failed unexpectedly: {type(exc).__name__}",
            ["Inspect input paths before retrying."],
            suppress=suppress,
        )
        return 2
    print(json.dumps(payload, indent=2))
    if not args.json:
        status = "OK" if exit_code == 0 else ("WARN" if exit_code == 1 else "FAIL")
        summary = f"tier={payload['overallTier']}, scanned={payload.get('filesScanned', 0)}, blockedTermsLoaded={payload.get('blockedTermsLoaded', 0)}"
        _common.print_script_report(
            status, exit_code, summary, _consider_next(payload), suppress=suppress
        )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
