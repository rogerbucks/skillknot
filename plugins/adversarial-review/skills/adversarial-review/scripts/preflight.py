#!/usr/bin/env python3
"""Deterministic pre-scan and privacy-tier classifier for adversarial-review.

Standard library only. Zero network calls. Zero subprocess calls. Read-only on inputs. Writes
nothing, except one small file of paths and hashes when --receipt is given.
Never prints secret, PII, or blocked-term values — only counts, categories, and line numbers.
Fails closed: anything requested but not read stops the review, and a cloud tier needs a stated
sensitivity as well as a clean scan, because patterns cannot recognise private prose.
"""

from __future__ import annotations

import argparse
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

from _common import (
    EMAIL_RE,
    HOME_PATH_RE,
    NON_PUBLIC_MARKERS,
    PERSONAL_RECORD_RE,
    PHONE_RE,
    SKIP_DIR_NAMES,
    find_account_matches,
    find_blocked_terms,
    find_bsb_matches,
    find_card_matches,
    find_secret_matches,
    find_tfn_matches,
    is_credential_path,
    is_private_path,
    is_probably_binary,
    is_voice_path,
    load_blocked_terms,
    print_script_report,
    scan_hidden_unicode,
    write_private_file,
)

DEFAULT_MAX_LINES = 500
DEFAULT_MAX_CHARS = 25_000
OVERLAY_FILE = Path.home() / ".config" / "skillknot" / "adversarial-review.md"
RECEIPT_DIR = Path.home() / ".local" / "state" / "skillknot" / "receipts"
PROVIDERS_RE = re.compile(r"(?im)^[-*\s]*approved-providers:\s*(.+)$")
CLOUD_TIERS = ("tier2_trusted", "tier3_public")


def approved_providers() -> list[str]:
    """Read the `approved-providers: a, b` line of the personal overlay, if there is one."""
    try:
        match = PROVIDERS_RE.search(OVERLAY_FILE.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return []
    if not match:
        return []
    return [name.strip().lower() for name in match.group(1).split(",") if name.strip()]


def write_receipt(payload: dict[str, Any], provider: str | None) -> str:
    """Save what was cleared, as paths and hashes only, for review_gate.py to check."""
    receipt_id = uuid.uuid4().hex
    body = {
        "createdAt": time.time(),
        "tier": payload["overallTier"],
        "provider": provider,
        "files": [
            {"path": str(Path(item["path"]).resolve()), "sha256": item["sha256"]}
            for item in payload["files"]
            if item["tier"] in CLOUD_TIERS
        ],
    }
    write_private_file(RECEIPT_DIR / f"{receipt_id}.json", json.dumps(body) + "\n")
    return receipt_id


def _iter_targets(raw_paths: list[str]) -> tuple[list[Path], list[dict[str, str]]]:
    """Return the regular files to scan, and everything requested that cannot be scanned."""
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
                onerror=lambda err: skip(
                    err.filename or "?", "unreadable_folder", "folder"
                ),
            ):
                for name in sorted(dirs):
                    child = Path(base) / name
                    if child.is_symlink():
                        skip(child, "symlink", "folder")
                    elif name in SKIP_DIR_NAMES:
                        skip(child, "skipped_folder", "tooling")
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIR_NAMES)
                for name in sorted(names):
                    child = Path(base) / name
                    if child.is_symlink():
                        skip(child, "symlink", "folder")
                    elif child.is_file():
                        files.append(child)
                    else:
                        skip(child, "not_a_regular_file", "folder")
            if len(files) + len(unscanned) == before:
                skip(target, "empty_folder", "argument")
        else:
            skip(target, "missing" if not target.exists() else "not_a_file", "argument")
    return files, unscanned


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

    def unscanned(reason: str) -> dict[str, Any]:
        return {
            "path": str(path),
            "tier": "BLOCKED_UNSCANNED",
            "categories": categories,
            "advisories": [reason],
            "hiddenMaxSeverity": "none",
            "hiddenBlocking": False,
        }

    if is_probably_binary(path):
        return unscanned("binary")
    try:
        data = path.read_bytes()
        text = io.StringIO(data.decode("utf-8"), newline=None).read()
    except (OSError, UnicodeDecodeError):
        return unscanned("unreadable_or_non_utf8")

    hidden = scan_hidden_unicode(text, strict=False)
    if hidden["count"]:
        categories["hidden_unicode"] = hidden["count"]

    pattern_hits = len(find_secret_matches(text))
    if pattern_hits:
        categories["raw_credential_pattern"] = pattern_hits

    personal_count = len(PERSONAL_RECORD_RE.findall(text))
    if personal_count:
        categories["personal_record"] = personal_count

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
            "personal_record",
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
    elif public_repo:
        tier = "BLOCKED_PUBLIC_LEAK" if has_public_leak else "tier3_public"
    elif cred_path or pattern_hits or private_path or personal_count:
        tier = "tier1_local"
    elif has_redactable_pii:
        tier = "tier1_redactable"
    else:
        tier = "tier2_trusted"

    return {
        "path": str(path),
        "tier": tier,
        "sha256": hashlib.sha256(data).hexdigest(),
        "categories": categories,
        "advisories": advisories,
        "hiddenMaxSeverity": hidden["maxSeverity"],
        "hiddenBlocking": hidden["blocking"],
    }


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

    files, unscanned = _iter_targets(raw_paths)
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

    named = {str(Path(raw)) for raw in raw_paths}
    unscanned += [
        {
            "path": r["path"],
            "reason": r["advisories"][0],
            "source": "argument" if r["path"] in named else "folder",
        }
        for r in results
        if r["tier"] == "BLOCKED_UNSCANNED"
    ]
    scanned = [r for r in results if r["tier"] != "BLOCKED_UNSCANNED"]
    # A file named by the caller is never waved through. Files met inside a folder can be left out
    # on request, and are then listed so that they are not sent. Tool folders are only listed.
    must_stop = not scanned or any(
        u["source"] == "argument" or (u["source"] == "folder" and not exclude_unscanned)
        for u in unscanned
    )

    tiers = {r["tier"] for r in scanned}
    has_loose_credential_files = any(
        "credential_path" in r["categories"]
        or "raw_credential_pattern" in r["categories"]
        for r in results
    )
    if "BLOCKED_HIDDEN_CHARS" in tiers:
        overall = "BLOCKED_HIDDEN_CHARS"
        exit_code = 2
    elif must_stop:
        overall = "BLOCKED_UNSCANNED"
        exit_code = 2
    elif "BLOCKED_PUBLIC_LEAK" in tiers:
        overall = "BLOCKED_PUBLIC_LEAK"
        exit_code = 1
    elif "tier1_local" in tiers or sensitivity == "private":
        overall = "tier1_local"
        exit_code = 0
    elif "tier1_redactable" in tiers:
        overall = "tier1_redactable"
        exit_code = 0
    elif public_repo:
        overall = "tier3_public"
        exit_code = 0
    elif sensitivity is None:
        overall = "NEEDS_SENSITIVITY"
        exit_code = 1
    else:
        overall = "tier2_trusted"
        exit_code = 0

    # Any provider may see public material. For the rest, the owner names who may.
    if (
        receipt
        and overall == "tier2_trusted"
        and not (
            provider and (owner_approved or provider.lower() in approved_providers())
        )
    ):
        overall = "NEEDS_PROVIDER"
        exit_code = 1

    warnings: list[str] = []
    if terms_err:
        warnings.append(terms_err)

    payload: dict[str, Any] = {
        "overallTier": overall,
        "publicRepo": public_repo,
        "sensitivity": "public" if public_repo else sensitivity,
        "filesScanned": len(scanned),
        "unscanned": unscanned,
        "blockedTermsLoaded": len(terms),
        "hasLooseCredentialFiles": has_loose_credential_files,
        "warnings": warnings,
        "files": results,
    }
    if receipt and overall in CLOUD_TIERS:
        payload["receipt"] = write_receipt(payload, provider)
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
    elif overall == "BLOCKED_UNSCANNED":
        notes.append(
            "Stop: something requested was not read (see `unscanned`), so nothing is cleared. "
            "Fix the path, or extract a PDF or Office file to text and scan that text."
        )
        if any(u["source"] == "folder" for u in payload["unscanned"]):
            notes.append(
                "For a folder that only holds images or similar, re-run with --exclude-unscanned "
                "and send none of the listed files."
            )
    elif overall == "NEEDS_SENSITIVITY":
        notes.append(
            "No known pattern was found, which does not prove the text is safe. State what it is: "
            "--sensitivity private for anything about a person's health, family, identity, money "
            "or legal affairs, or --sensitivity general. Ask the owner if it is not obvious."
        )
    elif overall == "NEEDS_PROVIDER":
        notes.append(
            "Ask the owner whether this provider may see the material. If yes, re-run with "
            "--provider NAME --owner-approved. To stop being asked, the owner can add the line "
            "`approved-providers: NAME` to ~/.config/skillknot/adversarial-review.md."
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
        notes.append("No known leak pattern found; run the isolated reviewer thread.")
    else:
        notes.append(
            "Proceed with an isolated read-only reviewer on a vetted tier2_trusted provider only."
        )
    if payload.get("receipt"):
        notes.append(
            f"Start the adversarial-reviewer with this line in its prompt: Receipt: {payload['receipt']}"
        )
    if payload.get("unscanned") and not overall.startswith("BLOCKED"):
        notes.append("Send none of the files or folders listed under `unscanned`.")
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
        "--sensitivity",
        choices=("private", "general"),
        default=None,
        help="What the material is. Needed for a cloud tier unless --public-repo is set",
    )
    parser.add_argument(
        "--exclude-unscanned",
        action="store_true",
        help="Carry on without the unreadable files found inside a folder, and list them",
    )
    parser.add_argument(
        "--receipt",
        action="store_true",
        help="Record what was cleared, so the cloud reviewer can start",
    )
    parser.add_argument(
        "--provider",
        default=None,
        help="Who runs the cloud model, such as a company name",
    )
    parser.add_argument(
        "--owner-approved",
        action="store_true",
        help="The owner approved this provider for this material, in their own words",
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
            sensitivity=args.sensitivity,
            exclude_unscanned=args.exclude_unscanned,
            receipt=args.receipt,
            provider=args.provider,
            owner_approved=args.owner_approved,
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
