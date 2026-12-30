#!/usr/bin/env python3
"""Deterministic pre-scan and privacy-tier classifier for adversarial-review.

Standard library only. Zero network calls. Zero subprocess calls. Read-only on inputs.
Never prints secret, PII, or blocked-term values — only counts, categories, and line numbers.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import (
    EMAIL_RE,
    HOME_PATH_RE,
    NON_PUBLIC_MARKERS,
    PHONE_RE,
    SECRET_RE,
    SKIP_DIR_NAMES,
    find_account_matches,
    find_blocked_terms,
    find_bsb_matches,
    find_card_matches,
    find_tfn_matches,
    is_credential_path,
    is_private_path,
    is_probably_binary,
    is_voice_path,
    load_blocked_terms,
    print_script_report,
    scan_hidden_unicode,
)

DEFAULT_MAX_LINES = 500
DEFAULT_MAX_CHARS = 25_000


def _iter_targets(raw_paths: list[str]) -> tuple[list[Path], int]:
    files: list[Path] = []
    skipped_symlinks = 0
    for raw in raw_paths:
        target = Path(raw)
        if target.is_symlink():
            skipped_symlinks += 1
            continue
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            for child in sorted(target.rglob("*")):
                if any(part in SKIP_DIR_NAMES for part in child.parts):
                    continue
                if child.is_symlink():
                    skipped_symlinks += 1
                    continue
                if child.is_file():
                    files.append(child)
    return files, skipped_symlinks


def scan_file(
    path: Path,
    *,
    terms: list[str],
    public_repo: bool = False,
    max_lines: int = DEFAULT_MAX_LINES,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict[str, Any]:
    """Classify one file without echoing any sensitive content."""
    categories: dict[str, int] = {}
    advisories: list[str] = []
    cred_path = is_credential_path(path)
    voice_path = is_voice_path(path)
    private_path = is_private_path(path)

    if cred_path:
        categories["credential_path"] = 1
    elif private_path:
        categories["private_path_marker"] = 1
    if voice_path:
        categories["voice_profile_path"] = 1

    if is_probably_binary(path):
        tier = "tier1_local" if private_path else "skipped_binary"
        return {
            "path": str(path),
            "tier": tier,
            "categories": categories,
            "advisories": advisories,
            "hiddenMaxSeverity": "none",
            "hiddenBlocking": False,
        }

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {
            "path": str(path),
            "tier": "tier1_local" if private_path else "skipped_unreadable",
            "categories": categories,
            "advisories": ["unreadable_or_non_utf8"],
            "hiddenMaxSeverity": "none",
            "hiddenBlocking": False,
        }

    hidden = scan_hidden_unicode(text, strict=False)
    if hidden["count"]:
        categories["hidden_unicode"] = hidden["count"]

    pattern_hits = len(SECRET_RE.findall(text))
    if pattern_hits:
        categories["raw_credential_pattern"] = pattern_hits

    tfn_count = len(find_tfn_matches(text))
    if tfn_count:
        categories["au_tfn"] = tfn_count

    card_count = len(find_card_matches(text))
    if card_count:
        categories["payment_card"] = card_count

    bsb_count = len(find_bsb_matches(text))
    if bsb_count:
        categories["bsb"] = bsb_count

    acct_count = len(find_account_matches(text))
    if acct_count:
        categories["bank_account"] = acct_count

    email_count = len(EMAIL_RE.findall(text))
    if email_count:
        categories["email"] = email_count

    phone_count = len(PHONE_RE.findall(text))
    if phone_count:
        categories["phone"] = phone_count

    path_count = len(HOME_PATH_RE.findall(text))
    if path_count:
        categories["local_path"] = path_count

    blocked_hits = find_blocked_terms(text, terms)
    if blocked_hits:
        categories["blocked_term"] = len(blocked_hits)

    non_public_count = len(NON_PUBLIC_MARKERS.findall(text))
    if non_public_count and public_repo:
        categories["non_public_marker"] = non_public_count

    line_count = len(text.splitlines())
    char_count = len(text)
    if line_count > max_lines:
        advisories.append(f"oversized_lines:{line_count}>{max_lines}")
    if char_count > max_chars:
        advisories.append(f"oversized_chars:{char_count}>{max_chars}")

    has_redactable_pii = any(
        k in categories
        for k in ("au_tfn", "payment_card", "bsb", "bank_account", "blocked_term")
    )
    has_public_leak = any(
        k in categories
        for k in (
            "raw_credential_pattern",
            "au_tfn",
            "payment_card",
            "bsb",
            "bank_account",
            "email",
            "phone",
            "local_path",
            "blocked_term",
            "non_public_marker",
            "private_path_marker",
            "credential_path",
            "voice_profile_path",
        )
    )

    if hidden["blocking"]:
        tier = "BLOCKED_HIDDEN_CHARS"
    elif cred_path or pattern_hits:
        tier = "tier1_local"
    elif private_path:
        tier = "tier1_redactable" if has_redactable_pii else "tier1_local"
    elif has_redactable_pii:
        tier = "tier1_redactable"
    elif public_repo:
        tier = "BLOCKED_PUBLIC_LEAK" if has_public_leak else "tier3_public"
    else:
        tier = "tier2_trusted"

    return {
        "path": str(path),
        "tier": tier,
        "categories": categories,
        "advisories": advisories,
        "hiddenMaxSeverity": hidden["maxSeverity"],
        "hiddenBlocking": hidden["blocking"],
    }


def run_preflight(
    raw_paths: list[str],
    *,
    public_repo: bool = False,
    terms_file: str | None = None,
    require_terms: bool = False,
    max_lines: int = DEFAULT_MAX_LINES,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> tuple[dict[str, Any], int]:
    """Run deterministic preflight across paths and return (result, exit_code)."""
    terms, terms_err = load_blocked_terms(terms_file)
    if terms_err and require_terms:
        return (
            {
                "overallTier": "BLOCKED_CONFIG",
                "error": terms_err,
                "blockedTermsLoaded": 0,
                "files": [],
            },
            2,
        )
    if require_terms and not terms:
        return (
            {
                "overallTier": "BLOCKED_CONFIG",
                "error": "No blocked terms loaded and --require-terms was set.",
                "blockedTermsLoaded": 0,
                "files": [],
            },
            2,
        )

    files, skipped_symlinks = _iter_targets(raw_paths)
    results = [
        scan_file(
            path,
            terms=terms,
            public_repo=public_repo,
            max_lines=max_lines,
            max_chars=max_chars,
        )
        for path in files
    ]

    tiers = {r["tier"] for r in results}
    has_loose_credential_files = any(
        "credential_path" in r["categories"]
        or "raw_credential_pattern" in r["categories"]
        for r in results
    )
    if "BLOCKED_HIDDEN_CHARS" in tiers:
        overall = "BLOCKED_HIDDEN_CHARS"
        exit_code = 2
    elif "BLOCKED_PUBLIC_LEAK" in tiers:
        overall = "BLOCKED_PUBLIC_LEAK"
        exit_code = 1
    elif "tier1_local" in tiers:
        overall = "tier1_local"
        exit_code = 0
    elif "tier1_redactable" in tiers:
        overall = "tier1_redactable"
        exit_code = 0
    elif public_repo:
        overall = "tier3_public"
        exit_code = 0
    else:
        overall = "tier2_trusted"
        exit_code = 0

    warnings: list[str] = []
    if terms_err:
        warnings.append(terms_err)

    payload: dict[str, Any] = {
        "overallTier": overall,
        "publicRepo": public_repo,
        "filesScanned": len(results),
        "skippedSymlinks": skipped_symlinks,
        "blockedTermsLoaded": len(terms),
        "hasLooseCredentialFiles": has_loose_credential_files,
        "warnings": warnings,
        "files": results,
    }
    return payload, exit_code


def _consider_next(payload: dict[str, Any]) -> list[str]:
    overall = payload["overallTier"]
    notes: list[str] = []
    if payload.get("hasLooseCredentialFiles"):
        notes.append(
            "Static secrets or keys were detected on disk; consider moving static secrets "
            "into a password manager rather than keeping loose files in agent-readable folders."
        )
    if overall == "BLOCKED_HIDDEN_CHARS":
        notes.append(
            "Halt immediately: high-severity hidden Unicode or control characters were found. "
            "Inspect findings locally and obtain explicit human approval before proceeding."
        )
    elif overall == "BLOCKED_PUBLIC_LEAK":
        notes.append(
            "Remove or redact the flagged leak categories before sending to a public repository or open provider."
        )
    elif overall == "BLOCKED_CONFIG":
        notes.append(
            "Provide a readable blocked-terms file or fix the file permissions before retrying."
        )
    elif overall == "tier1_local":
        notes.append(
            "Route strictly to the local loopback inference runner (omlx_review.py) and never send raw text to cloud."
        )
    elif overall == "tier1_redactable":
        notes.append(
            "Either review locally via omlx_review.py or run redact.py first to promote a scrubbed copy to tier2_trusted."
        )
    elif overall == "tier3_public":
        notes.append("Clean for public-tier review; run the isolated reviewer thread.")
    else:
        notes.append(
            "Proceed with an isolated read-only reviewer on a vetted tier2_trusted provider only."
        )
    return notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic preflight scan and privacy-tier classifier."
    )
    parser.add_argument("paths", nargs="+", help="Files or directories to scan")
    parser.add_argument(
        "--public-repo",
        action="store_true",
        help="Enforce strict public-repo leak rules",
    )
    parser.add_argument(
        "--terms-file", default=None, help="Optional blocked terms file"
    )
    parser.add_argument(
        "--require-terms",
        action="store_true",
        help="Fail closed if blocked terms cannot be loaded or are empty",
    )
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    parser.add_argument("--quiet", action="store_true", help="Suppress SCRIPT REPORT")
    args = parser.parse_args(argv)
    suppress_report = bool(args.json or args.quiet)

    try:
        payload, exit_code = run_preflight(
            args.paths,
            public_repo=args.public_repo,
            terms_file=args.terms_file,
            require_terms=args.require_terms,
            max_lines=args.max_lines,
            max_chars=args.max_chars,
        )
    except Exception as exc:  # noqa: BLE001
        err_payload = {"overallTier": "FAIL", "error": str(exc)}
        print(json.dumps(err_payload, indent=2))
        print_script_report(
            "FAIL",
            2,
            f"Preflight failed unexpectedly: {type(exc).__name__}",
            ["Inspect the input paths and permissions before retrying."],
            suppress=suppress_report,
        )
        return 2

    if args.json:
        print(json.dumps(payload, indent=2))
        return exit_code

    print(json.dumps(payload, indent=2))
    status = "OK" if exit_code == 0 else ("WARN" if exit_code == 1 else "FAIL")
    summary = (
        f"tier={payload['overallTier']}, scanned={payload.get('filesScanned', 0)}, "
        f"blockedTermsLoaded={payload.get('blockedTermsLoaded', 0)}"
    )
    print_script_report(
        status,
        exit_code,
        summary,
        _consider_next(payload),
        suppress=suppress_report,
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
