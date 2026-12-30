#!/usr/bin/env python3
"""Deterministic local Tier-1 to Tier-2 redactor for non-credential documents.

Standard library only. Zero network calls. Zero subprocess calls.
Refuses symlinks, raw credential/voice files, and high-severity hidden Unicode.
Refuses private folders, personal records, an empty blocked-terms list, and a file where nothing
was replaced, because a copy that only looks scrubbed is worse than none. Never overwrites a file.
Prints ONLY category replacement counts — never raw values.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import (
    EMAIL_RE,
    HOME_PATH_RE,
    PERSONAL_RECORD_RE,
    PHONE_RE,
    find_account_matches,
    find_blocked_terms,
    find_bsb_matches,
    find_card_matches,
    find_secret_matches,
    find_tfn_matches,
    is_credential_path,
    is_private_path,
    load_blocked_terms,
    print_script_report,
    scan_hidden_unicode,
    write_private_file,
)


def _replace_spans(
    text: str,
    spans: list[tuple[int, int]],
    prefix: str,
    mapping: dict[str, str],
    value_to_token: dict[str, str],
    counts: dict[str, int],
) -> str:
    if not spans:
        return text
    # Assign tokens left-to-right for deterministic numbering, then apply right-to-left.
    replacements: list[tuple[int, int, str]] = []
    for start, end in sorted(spans):
        val = text[start:end]
        key = f"{prefix}:{val.lower()}"
        if key not in value_to_token:
            counts[prefix] = counts.get(prefix, 0) + 1
            token = f"[{prefix}_{counts[prefix]}]"
            value_to_token[key] = token
            mapping[token] = val
        replacements.append((start, end, value_to_token[key]))

    out = text
    for start, end, token in reversed(replacements):
        out = out[:start] + token + out[end:]
    return out


def _replace_regex(
    text: str,
    pattern: re.Pattern[str],
    prefix: str,
    mapping: dict[str, str],
    value_to_token: dict[str, str],
    counts: dict[str, int],
    *,
    trim_leading_delim: bool = False,
) -> str:
    spans: list[tuple[int, int]] = []
    for match in pattern.finditer(text):
        start, end = match.start(), match.end()
        if trim_leading_delim and start < end and text[start] in " \t'\"(=:,":
            start += 1
        if start < end:
            spans.append((start, end))
    return _replace_spans(text, spans, prefix, mapping, value_to_token, counts)


def redact_text(
    text: str, terms: list[str]
) -> tuple[str, dict[str, int], dict[str, str]]:
    """Replace structured PII and blocked terms with stable typed placeholders."""
    mapping: dict[str, str] = {}
    value_to_token: dict[str, str] = {}
    counts: dict[str, int] = {}

    out = text
    out = _replace_spans(
        out, find_tfn_matches(out), "TFN", mapping, value_to_token, counts
    )
    out = _replace_spans(
        out, find_card_matches(out), "CARD", mapping, value_to_token, counts
    )
    out = _replace_spans(
        out, find_bsb_matches(out), "BSB", mapping, value_to_token, counts
    )
    out = _replace_spans(
        out, find_account_matches(out), "ACCT", mapping, value_to_token, counts
    )
    out = _replace_regex(out, EMAIL_RE, "EMAIL", mapping, value_to_token, counts)
    out = _replace_regex(out, PHONE_RE, "PHONE", mapping, value_to_token, counts)
    out = _replace_regex(
        out,
        HOME_PATH_RE,
        "PATH",
        mapping,
        value_to_token,
        counts,
        trim_leading_delim=True,
    )

    for term in sorted(terms, key=len, reverse=True):
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", re.IGNORECASE)
        out = _replace_regex(out, pat, "BLOCKED", mapping, value_to_token, counts)

    return out, counts, mapping


def _residual_categories(text: str, terms: list[str]) -> list[str]:
    leftovers: list[str] = []
    if find_secret_matches(text):
        leftovers.append("raw_secret")
    if find_tfn_matches(text):
        leftovers.append("au_tfn")
    if find_card_matches(text):
        leftovers.append("payment_card")
    if find_bsb_matches(text):
        leftovers.append("bsb")
    if find_account_matches(text):
        leftovers.append("bank_account")
    if EMAIL_RE.search(text):
        leftovers.append("email")
    if PHONE_RE.search(text):
        leftovers.append("phone")
    if HOME_PATH_RE.search(text):
        leftovers.append("local_path")
    if find_blocked_terms(text, terms):
        leftovers.append("blocked_term")
    return leftovers


def redact_file(
    input_path: Path,
    out_path: Path,
    *,
    map_out_path: Path | None = None,
    terms_file: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Redact input_path into out_path with strict fail-closed checks."""
    if input_path.is_symlink():
        return {
            "ok": False,
            "code": "REFUSED_SYMLINK",
            "reason": "Input is a symlink.",
        }, 2
    if not input_path.is_file():
        return {
            "ok": False,
            "code": "INPUT_NOT_FOUND",
            "reason": "Input file not found.",
        }, 2
    if is_credential_path(input_path):
        return {
            "ok": False,
            "code": "REFUSED_CREDENTIAL",
            "reason": "Credential and private key files must stay strictly local.",
        }, 2

    if is_private_path(input_path):
        return {
            "ok": False,
            "code": "REFUSED_PRIVATE_PATH",
            "reason": "Files in a private folder stay local; redaction does not promote them.",
        }, 2
    for target in (out_path, map_out_path):
        if target is not None and (target.exists() or target.is_symlink()):
            return {
                "ok": False,
                "code": "OUTPUT_EXISTS",
                "reason": "An output file already exists; choose a new path.",
            }, 2
    if map_out_path is not None and map_out_path.resolve() == out_path.resolve():
        return {
            "ok": False,
            "code": "OUTPUT_CLASH",
            "reason": "--out and --map-out must be different files.",
        }, 2

    terms, terms_err = load_blocked_terms(terms_file)
    if not terms:
        return {
            "ok": False,
            "code": "BLOCKED_TERMS_MISSING",
            "reason": terms_err
            or "Names are only removed if they are in the blocked-terms file.",
        }, 2

    try:
        raw = input_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "ok": False,
            "code": "INPUT_READ_ERROR",
            "reason": f"Could not read UTF-8 input: {type(exc).__name__}",
        }, 2

    hidden = scan_hidden_unicode(raw, strict=False)
    if hidden["blocking"]:
        return {
            "ok": False,
            "code": "BLOCKED_HIDDEN_CHARS",
            "reason": f"Found blocking hidden Unicode ({hidden['maxSeverity']}).",
            "hiddenCount": hidden["count"],
        }, 2

    if find_secret_matches(raw):
        return {
            "ok": False,
            "code": "REFUSED_RAW_SECRET",
            "reason": "File contains raw API keys, passwords or private key material; keep strictly local.",
        }, 2
    if PERSONAL_RECORD_RE.search(raw):
        return {
            "ok": False,
            "code": "REFUSED_PERSONAL_RECORD",
            "reason": "File holds identity or health details that placeholders cannot make safe.",
        }, 2

    redacted, counts, mapping = redact_text(raw, terms)
    leftovers = _residual_categories(redacted, terms)
    if leftovers:
        return {
            "ok": False,
            "code": "RESIDUAL_PII_DETECTED",
            "reason": "Post-redaction verification found remaining sensitive patterns.",
            "residualCategories": leftovers,
        }, 2

    if not counts:
        return {
            "ok": False,
            "code": "NOTHING_REDACTED",
            "reason": "No known pattern or blocked term was found, so nothing was cleared.",
        }, 2

    write_private_file(out_path, redacted)
    if map_out_path is not None:
        write_private_file(map_out_path, json.dumps(mapping, indent=2) + "\n")

    return {
        "ok": True,
        "code": "REDACTED_OK",
        "outPath": str(out_path),
        "mapOutPath": str(map_out_path) if map_out_path else None,
        "counts": counts,
        "totalReplacements": sum(counts.values()),
        "blockedTermsLoaded": len(terms),
        "needsHumanApproval": True,
    }, 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic local Tier-1 to Tier-2 redactor."
    )
    parser.add_argument("--input", required=True, help="Source text file to redact")
    parser.add_argument(
        "--out", required=True, help="Destination path for redacted copy"
    )
    parser.add_argument(
        "--map-out",
        default=None,
        help="Optional local-only 0o600 JSON map of placeholders to original values",
    )
    parser.add_argument(
        "--terms-file", default=None, help="Blocked terms file, if not the default one"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    parser.add_argument("--quiet", action="store_true", help="Suppress SCRIPT REPORT")
    args = parser.parse_args(argv)
    suppress_report = bool(args.json or args.quiet)

    try:
        payload, exit_code = redact_file(
            Path(args.input),
            Path(args.out),
            map_out_path=Path(args.map_out) if args.map_out else None,
            terms_file=args.terms_file,
        )
    except Exception as exc:  # noqa: BLE001
        err_payload = {"ok": False, "code": "FAIL", "reason": type(exc).__name__}
        print(json.dumps(err_payload, indent=2))
        print_script_report(
            "FAIL",
            2,
            f"Redaction failed unexpectedly: {type(exc).__name__}",
            [
                "Inspect input/output paths and permissions; do not send raw input to cloud."
            ],
            suppress=suppress_report,
        )
        return 2

    print(json.dumps(payload, indent=2))
    if args.json:
        return exit_code

    if exit_code == 0:
        summary = (
            f"code={payload['code']}, replacements={payload['totalReplacements']}, "
            f"blockedTermsLoaded={payload['blockedTermsLoaded']}"
        )
        next_steps = [
            "Ask the owner to read the --out file and approve it: unlisted names, addresses and prose are not removed.",
            "After approval, pass only the --out file to a vetted tier2_trusted reviewer subagent.",
            "Keep any --map-out file strictly local (0o600) and never upload it to cloud.",
        ]
        status = "OK"
    else:
        summary = f"code={payload['code']}, reason={payload.get('reason', '')}"
        next_steps = [
            "Keep the file strictly in tier1_local (use omlx_review.py) and do not send it to cloud.",
        ]
        status = "FAIL"
    print_script_report(
        status, exit_code, summary, next_steps, suppress=suppress_report
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
