# no-report
"""Shared deterministic privacy, Unicode, PII, and reporting helpers for adversarial-review.

Standard library only. Zero network calls. Zero subprocess calls.
"""

from __future__ import annotations

import datetime
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

UTC = datetime.timezone(datetime.timedelta(0))
DEFAULT_TERMS_FILE = Path.home() / ".config" / "skillknot" / "blocked-terms.md"
MISSING_DEFAULT_TERMS_MSG = (
    "No blocked-terms file at ~/.config/skillknot/blocked-terms.md, "
    "so private names were not checked."
)

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Not a year range such as 2024-2025. The last branch is a number written without spaces.
PHONE_RE = re.compile(
    r"(?<!\w)(?!(?:19|20)\d\d[-.\s](?:19|20)\d\d(?!\w))(?:"
    r"(?:\+?\d{1,3}[-.\s])?(?:\(?\d{1,4}\)?[-.\s])?\d{3,4}[-.\s]\d{3,4}"
    r"|(?:\+61|0)[2-478]\d{8}"
    r")(?!\w)"
)
HOME_PATH_RE = re.compile(
    r"(?:^|[\s'\"(=:,])"
    r"(?:/(?:Users|home|opt|Library|Applications|Volumes|etc|var|tmp|private)/[^\s'\"),;]*"
    r"|~/[^\s'\"),;]*"
    r"|[A-Za-z]:\\Users\\[^\s'\"),;]*)"
)
LOCAL_PATH_SHORT_RE = re.compile(
    r"(?:^|[\s'\"(=:,])"
    r"(?:/(?:Users|home|opt|Library|Applications|Volumes|etc|var|tmp|private)/"
    r"|~/|[A-Za-z]:\\)"
)
CURRENCY_RE = re.compile(
    r"[$€£¥]"
    r"|\b(?:AUD|USD|GBP|EUR|NZD|CAD)\b"
    r"|\bdollars?\b"
    r"|\b\d+(?:\.\d+)?[kKmMbB]\b",
    re.IGNORECASE,
)
SECRET_RE = re.compile(
    r"(?:"
    r"gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"
    r"|whsec_[A-Za-z0-9]{16,}"
    r"|glpat-[A-Za-z0-9_-]{20,}"
    r"|npm_[A-Za-z0-9]{30,}"
    r"|A[KS]IA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|xox[baprs]-[0-9A-Za-z-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r")"
)
URL_LOGIN_RE = re.compile(
    r"\b[a-z][a-z0-9+.-]{1,20}://[^\s/:@]{0,200}:([^\s/@]{1,200})@", re.IGNORECASE
)
_SECRET_NAME = r"(?:password|passwd|passphrase|pwd|secret|token|(?:api|access|private|secret)[_-]?key)"
# A quoted value anywhere, or a whole `NAME=value` / `name: value` line. Code that only reads a
# secret from somewhere else, such as `token = get_token()`, must not match.
SECRET_QUOTED_RE = re.compile(
    rf"""(?i){_SECRET_NAME}["']?\s*(?::=|[:=])\s*["']([^\s"']{{8,}})["']"""
)
SECRET_LINE_RE = re.compile(
    rf"(?im)^[ \t]*(?:[-*] |export )?[\w.-]*{_SECRET_NAME}(?:=|:[ \t]*)([^\s\"'()\[\]{{}},]{{8,}})[ \t]*$"
)
PLACEHOLDER_RE = re.compile(
    r"(?i)[<>${}()]|^\[|x{4,}|\*{3,}|\.{3}|example|placeholder|change[-_]?me|redacted|your[-_]"
    r"|^(?:password|secret|token|user|pass)$"
    # Test values, and names of settings such as "X-Auth-Token", which hold no digits.
    r"|(?<![a-z])(?:test|fake|dummy|mock|demo|sample|fixture)(?![a-z])"
    r"|^(?=\D+$)[\w.-]*(?<![a-z])(?:password|secret|token|key)(?![a-z])[\w.-]*$"
)
# Details that identify a person or describe their health. Pattern redaction cannot make text
# holding these safe, so it stays local. Unlabelled names and prose are NOT detected.
PERSONAL_RECORD_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:dob|d\.o\.b\.|date\s+of\s+birth|born(?:\s+on)?)\b[\s:#=-]{0,4}\d{1,4}[/. -](?:\d{1,2}|[a-z]{3,9})[/. -]\d{1,4}"
    r"|\bmedicare(?:\s+(?:card|number|no\.?))*[\s:#=-]{0,4}\d{4}[\s-]?\d{5}[\s-]?\d"
    r"|\bpassport(?:\s+(?:number|no\.?))?[\s:#=-]{0,4}[a-z]{1,2}\d{7}\b"
    r"|\b(?:driver'?s?\s+)?licen[cs]e\s+(?:number|no\.?)[\s:#=-]{0,4}\d{6,10}\b"
    r"|\bdiagnosed\s+with\b|\bpatient\s+(?:name|id|record)\b"
    r")"
)
TFN_CONTEXT_RE = re.compile(
    r"(?i)\b(?:tfn|tax\s+file\s+number)\b[\s:#=-]{0,6}(\d[\d\s-]{6,12}\d)"
)
TFN_CANDIDATE_RE = re.compile(r"\b\d{3}[\s-]\d{3}[\s-]\d{3}\b")
BSB_CONTEXT_RE = re.compile(r"(?i)\bbsb\b[\s:#=-]{0,6}(\d{3}[\s-]?\d{3})\b")
BSB_DASH_RE = re.compile(r"\b\d{3}-\d{3}\b")
ACCT_CONTEXT_RE = re.compile(
    r"(?i)\b(?:account(?:\s+number|\s+no\.?)?|acct(?:\s+no\.?)?|iban)\b"
    r"[\s:#=-]{0,8}([A-Z]{2}\d{2}[A-Z0-9\s-]{8,30}|\d[\d\s-]{5,18}\d)"
)
CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[\s-]?){13,19}(?!\d)")

PRIVATE_PATH_MARKERS = frozenset(
    {
        "private",
        "secret",
        "secrets",
        "quarantine",
        "credentials",
        "credential",
        "tier1",
        "tier1_local",
        "tier1_private",
    }
)
VOICE_FILENAME_RE = re.compile(r"(?i)(?:^|[-_])voice\.md$")
CREDENTIAL_EXTENSIONS = frozenset({".env", ".pem", ".key", ".p12", ".pfx", ".kdbx"})
CREDENTIAL_FILENAMES = frozenset(
    {
        ".env",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "credentials.json",
        "secrets.json",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".pgpass",
        ".git-credentials",
    }
)
NON_PUBLIC_MARKERS = re.compile(
    r"(?i)\b(?:tier1_local|tier1_private|internal\s+only|do\s+not\s+distribute)\b"
)

SKIP_DIR_NAMES = frozenset(
    {".git", ".cache", "node_modules", "__pycache__", ".venv", "venv"}
)
BINARY_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".whl",
        ".pyc",
        ".pyo",
        ".so",
        ".dylib",
        ".sqlite",
        ".db",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".mp3",
        ".mp4",
        ".mov",
    }
)

HANGUL_FILLERS = frozenset({0x115F, 0x1160, 0x3164, 0xFFA0})
BIDI_OVERRIDES = frozenset(
    {0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069}
)
SAFE_CC = frozenset({0x09, 0x0A, 0x0D})

_SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def _is_emoji_zwj_context(text: str, idx: int) -> bool:
    """Allow U+200D only when directly joining non-ASCII emoji-range codepoints."""
    if idx <= 0 or idx >= len(text) - 1:
        return False
    prev_cp = ord(text[idx - 1])
    next_cp = ord(text[idx + 1])
    return prev_cp >= 0x2300 and next_cp >= 0x2300


def _is_emoji_variation_context(text: str, idx: int) -> bool:
    """Allow one U+FE0F straight after a symbol that has an emoji form, or inside a keycap."""
    if idx <= 0:
        return False
    prev = text[idx - 1]
    if prev in "0123456789#*":
        return text[idx + 1 : idx + 2] == "\u20e3"
    return (
        unicodedata.category(prev) in ("So", "Sm") or prev in "\u203c\u2049\u3030\u303d"
    )


def scan_hidden_unicode(text: str, *, strict: bool = False) -> dict[str, Any]:
    """Detect hidden Unicode, variation selectors, ANSI escapes, and raw controls."""
    findings: list[dict[str, Any]] = []
    max_sev = "none"

    def record(pos: int, code: str, severity: str, label: str) -> None:
        nonlocal max_sev
        line = text.count("\n", 0, pos) + 1
        last_nl = text.rfind("\n", 0, pos)
        col = pos - last_nl
        if _SEVERITY_RANK[severity] > _SEVERITY_RANK[max_sev]:
            max_sev = severity
        findings.append(
            {
                "line": line,
                "col": col,
                "code": code,
                "severity": severity,
                "label": label,
            }
        )

    ansi_spans: list[tuple[int, int]] = []
    for match in ANSI_ESCAPE_RE.finditer(text):
        ansi_spans.append((match.start(), match.end()))
        record(match.start(), "ANSI_ESC", "high", "ANSI escape sequence")

    skip_indices: set[int] = set()
    for start, end in ansi_spans:
        skip_indices.update(range(start, end))

    for idx, ch in enumerate(text):
        if idx in skip_indices:
            continue
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if 0xE0000 <= cp <= 0xE007F:
            record(idx, f"U+{cp:04X}", "critical", "Unicode tag character")
        elif cp in BIDI_OVERRIDES:
            record(idx, f"U+{cp:04X}", "high", "Bidi override or isolate")
        elif 0xE0100 <= cp <= 0xE01EF:
            record(idx, f"U+{cp:04X}", "high", "Variation selector supplement")
        elif cp == 0xFE0F and not strict and _is_emoji_variation_context(text, idx):
            continue
        elif 0xFE00 <= cp <= 0xFE0F:
            record(idx, f"U+{cp:04X}", "high", "BMP variation selector")
        elif cp == 0x001B:
            record(idx, f"U+{cp:04X}", "high", "Raw ESC control")
        elif cat == "Cc" and cp not in SAFE_CC:
            record(idx, f"U+{cp:04X}", "high", "Control character")
        elif cp == 0x200D and not strict and _is_emoji_zwj_context(text, idx):
            continue
        elif cp == 0x034F:
            record(idx, f"U+{cp:04X}", "medium", "Combining grapheme joiner")
        elif cp == 0x2800:
            record(idx, f"U+{cp:04X}", "medium", "Braille pattern blank")
        elif cp in HANGUL_FILLERS:
            record(idx, f"U+{cp:04X}", "medium", "Hangul filler")
        elif cat == "Cf":
            record(idx, f"U+{cp:04X}", "medium", "Format control character")

    blocking = (
        bool(findings) if strict else _SEVERITY_RANK[max_sev] >= _SEVERITY_RANK["high"]
    )
    return {
        "count": len(findings),
        "maxSeverity": max_sev,
        "blocking": blocking,
        "findings": findings,
    }


def is_valid_au_tfn(raw: str) -> bool:
    """Validate an Australian Tax File Number (8 or 9 digits) using mod-11 weights."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 9:
        weights = (1, 4, 3, 7, 5, 8, 6, 9, 10)
    elif len(digits) == 8:
        weights = (10, 7, 8, 4, 6, 3, 5, 1)
    else:
        return False
    total = sum(int(d) * w for d, w in zip(digits, weights))
    return total > 0 and total % 11 == 0


def is_valid_luhn(raw: str) -> bool:
    """Validate a payment card number (13-19 digits) using the Luhn checksum."""
    digits = re.sub(r"\D", "", raw)
    if not (13 <= len(digits) <= 19):
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def load_blocked_terms(
    terms_file: Path | str | None = None,
) -> tuple[list[str], str | None]:
    """Load lowercase blocked terms from Markdown bullets without silencing errors."""
    path = Path(terms_file) if terms_file else DEFAULT_TERMS_FILE
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if terms_file:
            return [], f"Blocked terms file not found: {path}"
        return [], MISSING_DEFAULT_TERMS_MSG
    except (OSError, UnicodeDecodeError) as exc:
        return (
            [],
            f"Cannot read blocked terms file ({path.name}): {getattr(exc, 'strerror', None) or exc}",
        )
    body = re.sub(r"\A---\n.*?\n---\n", "", raw, flags=re.DOTALL)
    terms: list[str] = []
    for line in body.splitlines():
        if line.startswith("- "):
            term = line[2:].strip().lower()
            if term:
                terms.append(term)
    if not terms:
        return [], f"Blocked terms file ({path.name}) has no terms in it."
    return terms, None


def find_blocked_terms(text: str, terms: list[str]) -> list[str]:
    """Return blocked terms matching on word boundaries (never raw substring noise)."""
    if not terms:
        return []
    matched: list[str] = []
    for term in terms:
        pattern = re.compile(
            rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", re.IGNORECASE
        )
        if pattern.search(text):
            matched.append(term)
    return matched


def is_credential_path(path: Path) -> bool:
    """True for credential files and private keys."""
    name = path.name.lower()
    if name in CREDENTIAL_FILENAMES or name.startswith(".env."):
        return True
    return path.suffix.lower() in CREDENTIAL_EXTENSIONS


def is_voice_path(path: Path) -> bool:
    """True for personal writing-voice guide files (tier2_trusted, never public)."""
    name = path.name.lower()
    return name == "voice.md" or bool(VOICE_FILENAME_RE.search(name))


def is_private_path(path: Path) -> bool:
    """True if any path component matches a private/restricted marker."""
    if is_credential_path(path):
        return True
    # The resolved path catches `notes.md` scanned from inside a private folder.
    return any(
        _marker_parts(candidate) & PRIVATE_PATH_MARKERS
        for candidate in (path, path.resolve())
    )


def _marker_parts(path: Path) -> set[str]:
    """Lowercase path parts, without the `/private` that macOS puts before its temp folders."""
    parts = [part.lower() for part in path.parts]
    if parts[1:2] == ["private"] and parts[2:3] and parts[2] in ("tmp", "var", "etc"):
        del parts[1]
    return set(parts)


def find_secret_matches(text: str) -> list[tuple[int, int]]:
    """Return spans of known key shapes, logins inside URLs, and assigned secret values."""
    spans = [match.span() for match in SECRET_RE.finditer(text)]
    for pattern in (URL_LOGIN_RE, SECRET_QUOTED_RE, SECRET_LINE_RE):
        for match in pattern.finditer(text):
            if PLACEHOLDER_RE.search(match.group(1)):
                continue
            if pattern is SECRET_LINE_RE and not re.search(r"\d", match.group(1)):
                continue
            if not _overlaps(match.span(1), spans):
                spans.append(match.span(1))
    return sorted(spans)


def is_probably_binary(path: Path) -> bool:
    """Cheap binary file sniff based on extension and NUL bytes in prefix."""
    if path.suffix.lower() in BINARY_EXTENSIONS:
        return True
    try:
        with path.open("rb") as fh:
            sample = fh.read(4096)
    except OSError:
        return True
    return b"\x00" in sample


def find_tfn_matches(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans of valid AU TFNs (labelled or formatted 9-digit)."""
    spans: list[tuple[int, int]] = []
    for match in TFN_CONTEXT_RE.finditer(text):
        val = match.group(1)
        if is_valid_au_tfn(val):
            spans.append((match.start(1), match.end(1)))
    for match in TFN_CANDIDATE_RE.finditer(text):
        span = (match.start(), match.end())
        if is_valid_au_tfn(match.group(0)) and not _overlaps(span, spans):
            spans.append(span)
    return sorted(spans)


def find_card_matches(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans of Luhn-valid payment card numbers."""
    spans: list[tuple[int, int]] = []
    for match in CARD_CANDIDATE_RE.finditer(text):
        raw = match.group(0).strip()
        if not raw:
            continue
        start = match.start() + (len(match.group(0)) - len(match.group(0).lstrip()))
        end = start + len(raw)
        if is_valid_luhn(raw):
            spans.append((start, end))
    return spans


def find_bsb_matches(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans of BSB numbers (labelled or NNN-NNN)."""
    spans: list[tuple[int, int]] = []
    for match in BSB_CONTEXT_RE.finditer(text):
        spans.append((match.start(1), match.end(1)))
    for match in BSB_DASH_RE.finditer(text):
        span = (match.start(), match.end())
        if not _overlaps(span, spans):
            spans.append(span)
    return sorted(spans)


def find_account_matches(text: str) -> list[tuple[int, int]]:
    """Return (start, end) spans of context-labelled bank account or IBAN values."""
    spans: list[tuple[int, int]] = []
    for match in ACCT_CONTEXT_RE.finditer(text):
        raw = match.group(1).strip()
        if len(re.sub(r"[\s-]", "", raw)) >= 6:
            start = match.start(1)
            end = start + len(raw)
            spans.append((start, end))
    return sorted(spans)


def _overlaps(span: tuple[int, int], existing: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(not (end <= es or start >= ee) for es, ee in existing)


def write_private_file(path: Path, content: str) -> None:
    """Write UTF-8 text without following symlinks and with 0o600 owner-only permissions."""
    if path.is_symlink():
        raise OSError(f"Refused to overwrite symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def print_script_report(
    status: str,
    exit_code: int,
    summary: str,
    consider_next: list[str],
    *,
    suppress: bool = False,
) -> None:
    """Print the standardized outcome-aware SCRIPT REPORT footer unless suppressed."""
    if suppress:
        return
    print()
    print("=== SCRIPT REPORT ===")
    print(f"Status: {status} (exit {exit_code})")
    print(f"Summary: {summary}")
    print("Consider next (for agent):")
    for item in consider_next:
        print(f"- {item}")
    sys.stdout.flush()
