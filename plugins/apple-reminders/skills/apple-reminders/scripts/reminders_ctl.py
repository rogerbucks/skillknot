#!/usr/bin/env python3
"""Fail-closed Apple Reminders CLI backed by EventKit and a local Markdown list-policy overlay.

Standard library only. Makes no network calls. Enforces ~/.config/skillknot/apple-reminders.md
on every read and write before returning data.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_POLICY_PATH = Path.home() / ".config" / "skillknot" / "apple-reminders.md"
DEFAULT_BIN_DIR = Path.home() / ".local" / "share" / "skillknot" / "bin"
SWIFT_SOURCE = Path(__file__).resolve().parent / "eventkit_helper.swift"

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
BIDI_OVERRIDES = frozenset(
    {0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069}
)
HANGUL_FILLERS = frozenset({0x115F, 0x1160, 0x3164, 0xFFA0})
SAFE_CC = frozenset({0x09, 0x0A, 0x0D})

ALL_DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
TIMED_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})$")
EVERY_RE = re.compile(r"^every:(\d+):(day|week|month|year)s?$", re.IGNORECASE)

PRIORITY_TO_INT = {
    "none": 0,
    "0": 0,
    "high": 1,
    "1": 1,
    "!1": 1,
    "medium": 5,
    "med": 5,
    "2": 5,
    "!2": 5,
    "5": 5,
    "low": 9,
    "3": 9,
    "!3": 9,
    "9": 9,
}


class PolicyError(RuntimeError):
    """Raised when the local list-policy overlay is missing, malformed, or violated."""


class ValidationError(RuntimeError):
    """Raised on malformed dates, ambiguous IDs, or unsafe hidden Unicode."""


class BackendError(RuntimeError):
    """Raised when the EventKit helper fails or is unavailable."""


@dataclasses.dataclass(frozen=True)
class ListPolicy:
    path: Path
    exists: bool
    default_list: str
    cloud_lists: tuple[str, ...]
    private_lists: tuple[str, ...]
    aliases: dict[str, str]
    notes_markdown: str

    def allowed_names(self, *, local_private: bool = False) -> list[str]:
        if local_private:
            seen: set[str] = set()
            merged: list[str] = []
            for item in (*self.cloud_lists, *self.private_lists):
                key = fold_name(item)
                if key and key not in seen:
                    seen.add(key)
                    merged.append(item)
            return merged
        priv_keys = {fold_name(x) for x in self.private_lists}
        return [x for x in self.cloud_lists if fold_name(x) not in priv_keys]

    def visible_default_list(self, *, local_private: bool = False) -> str:
        allowed_keys = {
            fold_name(x) for x in self.allowed_names(local_private=local_private)
        }
        return self.default_list if fold_name(self.default_list) in allowed_keys else ""

    def visible_aliases(self, *, local_private: bool = False) -> dict[str, str]:
        allowed_by_key = {
            fold_name(x): x for x in self.allowed_names(local_private=local_private)
        }
        return {
            alias: allowed_by_key[fold_name(target)]
            for alias, target in self.aliases.items()
            if fold_name(target) in allowed_by_key
        }

    def visible_notes(self, *, local_private: bool = False) -> str:
        if local_private or not self.notes_markdown:
            return self.notes_markdown
        return filter_notes_for_cloud(self.notes_markdown, self.private_lists)

    def classify(self, list_title: str) -> str:
        key = fold_name(list_title)
        cloud_keys = {fold_name(x) for x in self.cloud_lists}
        priv_keys = {fold_name(x) for x in self.private_lists}
        # Fail-closed precedence: if listed in both, private wins.
        if key in priv_keys:
            return "private"
        if key in cloud_keys:
            return "cloud"
        return "unclassified"

    def resolve_list(self, raw_name: str | None, *, local_private: bool = False) -> str:
        target = (raw_name or "").strip()
        if not target:
            target = self.default_list.strip()
        if not target:
            raise PolicyError(
                f"No list specified and no default_list configured in {self.path}."
            )
        folded = fold_name(target)
        used_alias = False
        if folded in self.aliases:
            target = self.aliases[folded]
            folded = fold_name(target)
            used_alias = True

        allowed_by_key = {
            fold_name(x): x for x in self.allowed_names(local_private=local_private)
        }
        if folded in allowed_by_key:
            return allowed_by_key[folded]

        tier = self.classify(target)
        if tier == "private" and not local_private:
            raise PolicyError(
                "Target list is marked private (local-only) in apple-reminders.md and blocked in cloud mode."
            )
        if used_alias and not local_private:
            raise PolicyError(
                f"Alias '{raw_name}' does not point to an allowed list in cloud_lists in {self.path}."
            )
        raise PolicyError(
            f"List '{target}' is not in cloud_lists in {self.path}. "
            "Add it to cloud_lists first if it is safe for cloud assistants."
        )


PRIVATE_HEADING_RE = re.compile(
    r"\b(private|local[- ]only|tier\s*1|secret|confidential|sensitive)\b",
    re.IGNORECASE,
)
MD_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})(?:\s+(.*?))?\s*$")
MD_SETEXT_RE = re.compile(r"^\s{0,3}(=+|-+)\s*$")
MD_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
MD_THEMATIC_BREAK_RE = re.compile(
    r"^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})\s*$"
)
MD_LIST_ITEM_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])(?:\s+(.*))?$")
MD_BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>")


def _line_mentions_private_list(line: str, private_lists: tuple[str, ...]) -> bool:
    folded_line = fold_name(line)
    for priv in private_lists:
        clean = priv.strip()
        if not clean:
            continue
        if clean[0].isalnum() and clean[-1].isalnum():
            if re.search(rf"(?<!\w){re.escape(clean)}(?!\w)", line, re.IGNORECASE):
                return True
        elif fold_name(clean) in folded_line:
            return True
    return False


def _match_fence_open(line: str) -> tuple[str, int] | None:
    m = MD_FENCE_RE.match(line)
    if not m:
        return None
    marker, info = m.group(1), m.group(2)
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker)


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    m = MD_FENCE_RE.match(line)
    if not m:
        return False
    marker, tail = m.group(1), m.group(2)
    return marker[0] == fence_char and len(marker) >= fence_len and not tail.strip()


def _has_unclosed_fence(lines: list[str]) -> bool:
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in lines:
        if not in_fence:
            opened = _match_fence_open(line)
            if opened is not None:
                in_fence = True
                fence_char, fence_len = opened
        elif _is_fence_close(line, fence_char, fence_len):
            in_fence = False
    return in_fence


def _indent_width(line: str) -> int:
    """Measure leading indentation width with Markdown 4-space tab stops."""
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


def _is_block_start(line: str) -> bool:
    return bool(
        not line.strip()
        or MD_HEADING_RE.match(line)
        or _match_fence_open(line) is not None
        or MD_LIST_ITEM_RE.match(line)
        or MD_BLOCKQUOTE_RE.match(line)
        or MD_THEMATIC_BREAK_RE.match(line)
    )


def _advance_skip_level(
    skip_level: int | None,
    level: int,
    heading_text: str,
    private_lists: tuple[str, ...],
) -> int | None:
    if skip_level is not None and level <= skip_level:
        skip_level = None
    if skip_level is None and (
        PRIVATE_HEADING_RE.search(heading_text)
        or _line_mentions_private_list(heading_text, private_lists)
    ):
        skip_level = level
    return skip_level


def _skip_indented_children(lines: list[str], start: int, item_indent: int) -> int:
    """Skip blank-separated indented blocks or nested list items under a dropped item."""
    i = start
    n = len(lines)
    while i < n:
        j = i
        while j < n and not lines[j].strip():
            j += 1
        if j >= n or MD_HEADING_RE.match(lines[j]):
            break
        indent = _indent_width(lines[j])
        if indent <= item_indent:
            break
        opened = _match_fence_open(lines[j])
        if opened is not None:
            f_char, f_len = opened
            i = j + 1
            while i < n and not _is_fence_close(lines[i], f_char, f_len):
                i += 1
            if i < n:
                i += 1
            continue
        i = j + 1
        while i < n and lines[i].strip() and not MD_HEADING_RE.match(lines[i]):
            if _match_fence_open(lines[i]) is not None:
                break
            child_li = MD_LIST_ITEM_RE.match(lines[i])
            if child_li and _indent_width(lines[i]) <= item_indent:
                break
            i += 1
    return i


def filter_notes_for_cloud(notes_markdown: str, private_lists: tuple[str, ...]) -> str:
    """Strip private sections, paragraphs, list items, and unclosed fences from overlay notes."""
    if not notes_markdown.strip():
        return ""
    lines = notes_markdown.splitlines()
    # Fail closed if any code fence is unclosed, since it can mask later private headings.
    if _has_unclosed_fence(lines):
        return ""

    kept: list[str] = []
    skip_level: int | None = None
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        if not line.strip():
            if skip_level is None:
                kept.append(line)
            i += 1
            continue

        opened = _match_fence_open(line)
        if opened is not None:
            f_char, f_len = opened
            fence_lines = [line]
            i += 1
            while i < n:
                fence_lines.append(lines[i])
                if _is_fence_close(lines[i], f_char, f_len):
                    i += 1
                    break
                i += 1
            if skip_level is None and not any(
                _line_mentions_private_list(fl, private_lists) for fl in fence_lines
            ):
                kept.extend(fence_lines)
            continue

        hdr_m = MD_HEADING_RE.match(line)
        if hdr_m:
            level = len(hdr_m.group(1))
            heading_text = re.sub(r"\s+#+\s*$", "", hdr_m.group(2) or "")
            skip_level = _advance_skip_level(
                skip_level, level, heading_text, private_lists
            )
            if skip_level is None:
                kept.append(line)
            i += 1
            continue

        if MD_THEMATIC_BREAK_RE.match(line):
            if skip_level is None:
                kept.append(line)
            i += 1
            continue

        if MD_BLOCKQUOTE_RE.match(line):
            bq_lines = [line]
            i += 1
            while (
                i < n
                and lines[i].strip()
                and (MD_BLOCKQUOTE_RE.match(lines[i]) or not _is_block_start(lines[i]))
            ):
                bq_lines.append(lines[i])
                i += 1
            if skip_level is None and not any(
                _line_mentions_private_list(bl, private_lists) for bl in bq_lines
            ):
                kept.extend(bq_lines)
            continue

        li_m = MD_LIST_ITEM_RE.match(line)
        if li_m:
            item_indent = _indent_width(line)
            own_lines = [line]
            i += 1
            while i < n and lines[i].strip() and not _is_block_start(lines[i]):
                own_lines.append(lines[i])
                i += 1
            item_private = skip_level is not None or any(
                _line_mentions_private_list(ol, private_lists) for ol in own_lines
            )
            if item_private:
                i = _skip_indented_children(lines, i, item_indent)
            else:
                kept.extend(own_lines)
            continue

        para_lines: list[str] = []
        while (
            i < n and not _is_block_start(lines[i]) and not MD_SETEXT_RE.match(lines[i])
        ):
            para_lines.append(lines[i])
            i += 1

        if para_lines and i < n and MD_SETEXT_RE.match(lines[i]):
            underline = lines[i]
            i += 1
            level = 1 if underline.lstrip().startswith("=") else 2
            heading_text = " ".join(pl.strip() for pl in para_lines)
            skip_level = _advance_skip_level(
                skip_level, level, heading_text, private_lists
            )
            if skip_level is None:
                kept.extend(para_lines)
                kept.append(underline)
            continue

        if not para_lines and i < n:
            # Standalone '=' underline without preceding paragraph text.
            para_lines.append(lines[i])
            i += 1

        para_private = any(
            _line_mentions_private_list(pl, private_lists) for pl in para_lines
        )
        if skip_level is None:
            if not para_private:
                kept.extend(para_lines)
            else:
                j = i
                if para_lines[-1].rstrip().endswith(":"):
                    while j < n and not lines[j].strip():
                        j += 1
                if j < n and MD_LIST_ITEM_RE.match(lines[j]):
                    i = j
                    while i < n:
                        li_m = MD_LIST_ITEM_RE.match(lines[i])
                        if not li_m:
                            break
                        item_indent = _indent_width(lines[i])
                        i += 1
                        while (
                            i < n and lines[i].strip() and not _is_block_start(lines[i])
                        ):
                            i += 1
                        i = _skip_indented_children(lines, i, item_indent)

    out_lines: list[str] = []
    for line in kept:
        if not line.strip() and (not out_lines or not out_lines[-1].strip()):
            continue
        out_lines.append(line)
    while out_lines and not out_lines[-1].strip():
        out_lines.pop()
    return "\n".join(out_lines)


def fold_name(text: str) -> str:
    return unicodedata.normalize("NFC", text.strip()).casefold()


def _is_emoji_variation_context(text: str, idx: int) -> bool:
    if idx <= 0:
        return False
    prev = text[idx - 1]
    if prev in "0123456789#*":
        return text[idx + 1 : idx + 2] == "\u20e3"
    return (
        unicodedata.category(prev) in ("So", "Sm") or prev in "\u203c\u2049\u3030\u303d"
    )


def _is_emoji_zwj_context(text: str, idx: int) -> bool:
    if idx <= 0 or idx >= len(text) - 1:
        return False
    return ord(text[idx - 1]) >= 0x2300 and ord(text[idx + 1]) >= 0x2300


def find_hidden_unicode(text: str) -> list[str]:
    """Return human-readable findings for hidden or control Unicode characters."""
    if not text:
        return []
    findings: list[str] = []
    skip: set[int] = set()
    for match in ANSI_ESCAPE_RE.finditer(text):
        findings.append("ANSI_ESC")
        skip.update(range(match.start(), match.end()))

    for idx, ch in enumerate(text):
        if idx in skip:
            continue
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if 0xE0000 <= cp <= 0xE007F:
            findings.append(f"U+{cp:04X} (tag)")
        elif cp in BIDI_OVERRIDES:
            findings.append(f"U+{cp:04X} (bidi)")
        elif 0xE0100 <= cp <= 0xE01EF:
            findings.append(f"U+{cp:04X} (variation-selector)")
        elif cp == 0xFE0F and _is_emoji_variation_context(text, idx):
            continue
        elif 0xFE00 <= cp <= 0xFE0F:
            findings.append(f"U+{cp:04X} (variation-selector)")
        elif cat == "Cc" and cp not in SAFE_CC:
            findings.append(f"U+{cp:04X} (control)")
        elif cp == 0x200D and _is_emoji_zwj_context(text, idx):
            continue
        elif cp in HANGUL_FILLERS or cp in (0x034F, 0x2800) or cat == "Cf":
            findings.append(f"U+{cp:04X} (hidden-format)")
    return findings


def assert_clean_input(label: str, value: str | None) -> None:
    if not value:
        return
    hits = find_hidden_unicode(value)
    if hits:
        joined = ", ".join(hits[:5])
        raise ValidationError(
            f"Refusing {label} containing hidden or control Unicode: {joined}"
        )


def _strip_inline_comment(raw: str) -> str:
    """Strip an unquoted inline # comment at a whitespace boundary."""
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(raw):
        ch = raw[i]
        if quote == '"':
            if ch == "\\" and i + 1 < len(raw):
                out.append(raw[i : i + 2])
                i += 2
                continue
            out.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue
        if quote == "'":
            if ch == "'" and i + 1 < len(raw) and raw[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            out.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or raw[i - 1].isspace()):
            break
        out.append(ch)
        i += 1
    return "".join(out).strip()


def _strip_yaml_scalar(raw: str) -> str:
    val = raw.strip()
    if not val:
        return ""
    if val[0] in ('"', "'"):
        quote = val[0]
        chars: list[str] = []
        i = 1
        closed = False
        while i < len(val):
            ch = val[i]
            if quote == '"':
                if ch == "\\":
                    if i + 1 >= len(val):
                        break
                    nxt = val[i + 1]
                    if nxt in ('"', "\\"):
                        chars.append(nxt)
                    else:
                        chars.append("\\" + nxt)
                    i += 2
                    continue
                if ch == '"':
                    closed = True
                    i += 1
                    break
                chars.append(ch)
                i += 1
            else:
                if ch == "'":
                    if i + 1 < len(val) and val[i + 1] == "'":
                        chars.append("'")
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                chars.append(ch)
                i += 1
        if not closed:
            raise PolicyError("Unclosed quoted YAML scalar.")
        trailing = val[i:].lstrip()
        if trailing and not trailing.startswith("#"):
            raise PolicyError("Unexpected trailing text after quoted YAML scalar.")
        return "".join(chars).strip()
    return _strip_inline_comment(val)


def _parse_inline_list(raw: str) -> list[str]:
    inner = raw.strip()[1:-1].strip()
    if not inner:
        return []
    items: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(inner):
                cur.append(inner[i : i + 2])
                i += 2
                continue
            cur.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            cur.append(ch)
        elif ch == ",":
            cleaned = _strip_yaml_scalar("".join(cur))
            if cleaned:
                items.append(cleaned)
            cur = []
        else:
            cur.append(ch)
        i += 1
    tail = _strip_yaml_scalar("".join(cur))
    if tail:
        items.append(tail)
    return items


def load_policy(policy_path: Path | None = None) -> ListPolicy:
    """Parse ~/.config/skillknot/apple-reminders.md fail-closed."""
    path = (
        policy_path
        or Path(
            os.environ.get("SKILLKNOT_REMINDERS_POLICY", str(DEFAULT_POLICY_PATH))
        ).expanduser()
    )

    if path.is_symlink():
        raise PolicyError(f"Refusing symlinked policy file: {path}")
    if not path.exists():
        return ListPolicy(
            path=path,
            exists=False,
            default_list="",
            cloud_lists=(),
            private_lists=(),
            aliases={},
            notes_markdown="",
        )
    if not path.is_file():
        raise PolicyError(f"Policy path is not a regular file: {path}")

    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PolicyError(f"Cannot read policy file {path}: {exc}") from exc

    hits = find_hidden_unicode(raw)
    if hits:
        raise PolicyError(
            f"Policy file {path} contains hidden Unicode ({', '.join(hits[:4])}); refusing fail-closed."
        )

    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        raise PolicyError(
            f"Policy file {path} must start with YAML frontmatter ('---') defining cloud_lists."
        )
    end_idx = normalized.find("\n---\n", 4)
    if end_idx == -1:
        if normalized.endswith("\n---"):
            end_idx = len(normalized) - 4
        else:
            raise PolicyError(f"Policy file {path} has unclosed YAML frontmatter.")

    fm_text = normalized[4:end_idx]
    body_text = normalized[end_idx + 5 :].strip()

    default_list = ""
    cloud_lists: list[str] = []
    private_lists: list[str] = []
    aliases: dict[str, str] = {}
    section: str | None = None

    for lineno, line in enumerate(fm_text.splitlines(), start=2):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        try:
            if indent == 0 and not (
                section in ("cloud_lists", "private_lists") and stripped.startswith("-")
            ):
                section = None
                key, sep, rest = stripped.partition(":")
                if not sep:
                    raise PolicyError(f"{path}:{lineno}: malformed frontmatter line.")
                k = key.strip()
                val = rest.strip()
                if k == "default_list":
                    default_list = _strip_yaml_scalar(val)
                elif k in ("cloud_lists", "private_lists"):
                    clean_val = _strip_inline_comment(val)
                    target = cloud_lists if k == "cloud_lists" else private_lists
                    if clean_val.startswith("[") and clean_val.endswith("]"):
                        target.extend(_parse_inline_list(clean_val))
                    elif not clean_val:
                        section = k
                    else:
                        raise PolicyError(
                            f"{path}:{lineno}: '{k}' must be a YAML list."
                        )
                elif k == "aliases":
                    clean_val = _strip_inline_comment(val)
                    if clean_val == "{}":
                        section = None
                    elif not clean_val:
                        section = "aliases"
                    else:
                        raise PolicyError(
                            f"{path}:{lineno}: 'aliases' must be a key: List Name mapping."
                        )
                else:
                    raise PolicyError(
                        f"{path}:{lineno}: unknown frontmatter key (expected default_list, cloud_lists, private_lists, or aliases)."
                    )
            else:
                if section in ("cloud_lists", "private_lists"):
                    if not stripped.startswith("-"):
                        raise PolicyError(
                            f"{path}:{lineno}: expected '- List Name' under {section}."
                        )
                    item = _strip_yaml_scalar(stripped[1:])
                    if item:
                        (
                            cloud_lists if section == "cloud_lists" else private_lists
                        ).append(item)
                elif section == "aliases":
                    akey, sep, arest = stripped.partition(":")
                    if not sep:
                        raise PolicyError(
                            f"{path}:{lineno}: expected 'alias: List Name' under aliases."
                        )
                    clean_key = fold_name(_strip_yaml_scalar(akey))
                    clean_val = _strip_yaml_scalar(arest)
                    if clean_key and clean_val:
                        aliases[clean_key] = clean_val
                else:
                    raise PolicyError(
                        f"{path}:{lineno}: unexpected indented line outside list or aliases block."
                    )
        except PolicyError as exc:
            msg = str(exc)
            prefix = f"{path}:{lineno}:"
            if msg.startswith(prefix):
                raise
            raise PolicyError(f"{prefix} {msg}") from exc

    return ListPolicy(
        path=path,
        exists=True,
        default_list=default_list,
        cloud_lists=tuple(cloud_lists),
        private_lists=tuple(private_lists),
        aliases=aliases,
        notes_markdown=body_text,
    )


def parse_due_spec(raw: str, *, now: datetime.datetime | None = None) -> dict[str, Any]:
    """Parse strict ISO local date ('YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM') or safe keyword."""
    text = raw.strip()
    ref = now or datetime.datetime.now().astimezone()
    low = text.lower()
    if low == "today":
        d = ref.date()
        return {"year": d.year, "month": d.month, "day": d.day, "allDay": True}
    if low == "tomorrow":
        d = ref.date() + datetime.timedelta(days=1)
        return {"year": d.year, "month": d.month, "day": d.day, "allDay": True}

    m_day = ALL_DAY_RE.match(text)
    if m_day:
        y, mo, da = (int(m_day.group(1)), int(m_day.group(2)), int(m_day.group(3)))
        try:
            datetime.date(y, mo, da)
        except ValueError as exc:
            raise ValidationError(f"Invalid calendar date '{text}': {exc}") from exc
        return {"year": y, "month": mo, "day": da, "allDay": True}

    m_time = TIMED_RE.match(text)
    if m_time:
        y, mo, da, hh, mm = (int(m_time.group(i)) for i in range(1, 6))
        try:
            datetime.datetime(y, mo, da, hh, mm)
        except ValueError as exc:
            raise ValidationError(f"Invalid date/time '{text}': {exc}") from exc
        return {
            "year": y,
            "month": mo,
            "day": da,
            "hour": hh,
            "minute": mm,
            "allDay": False,
        }

    raise ValidationError(
        f"Invalid due date '{raw}'. Use YYYY-MM-DD (all-day), YYYY-MM-DDTHH:MM (local time), 'today', or 'tomorrow'."
    )


def parse_priority(raw: str | int) -> int:
    key = str(raw).strip().lower()
    if key not in PRIORITY_TO_INT:
        raise ValidationError(
            f"Invalid priority '{raw}'. Expected none, high (!1), medium (!2), or low (!3)."
        )
    return PRIORITY_TO_INT[key]


def format_priority_badge(priority: int) -> str:
    if 1 <= priority <= 4:
        return "!1"
    if priority == 5:
        return "!2"
    if 6 <= priority <= 9:
        return "!3"
    return "-"


def parse_recurrence(raw: str) -> dict[str, Any] | None:
    text = raw.strip().lower()
    if text in ("none", "clear", "off"):
        return None
    preset = {
        "daily": ("day", 1),
        "weekly": ("week", 1),
        "biweekly": ("week", 2),
        "fortnightly": ("week", 2),
        "monthly": ("month", 1),
        "yearly": ("year", 1),
        "annually": ("year", 1),
    }
    if text in preset:
        unit, interval = preset[text]
        return {"unit": unit, "interval": interval}
    m = EVERY_RE.match(text)
    if m:
        interval = int(m.group(1))
        if interval < 1 or interval > 365:
            raise ValidationError("Recurrence interval must be between 1 and 365.")
        return {"unit": m.group(2).lower(), "interval": interval}
    raise ValidationError(
        f"Invalid recurrence '{raw}'. Use daily, weekly, biweekly, monthly, yearly, every:<N>:<day|week|month|year>, or none."
    )


def clean_id_chars(uid: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]", "", uid.lower())
    if len(cleaned) >= 6:
        return cleaned
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()


def assign_short_ids(items: list[dict[str, Any]]) -> dict[str, str]:
    """Map canonical uid -> unique short prefix (>=6 chars) across items."""
    cleaned_map = {str(it["uid"]): clean_id_chars(str(it["uid"])) for it in items}
    result: dict[str, str] = {}
    all_cleaned = list(cleaned_map.items())
    for uid, cleaned in all_cleaned:
        length = 6
        while length < len(cleaned):
            prefix = cleaned[:length]
            collisions = [
                other_uid
                for other_uid, other_c in all_cleaned
                if other_uid != uid and other_c.startswith(prefix)
            ]
            if not collisions:
                break
            length += 1
        result[uid] = cleaned[:length]
    return result


def _redact_hidden_unicode(
    text: str, *, local_private: bool = False
) -> tuple[str, list[str]]:
    """Redact text containing hidden or control Unicode when running in cloud mode."""
    hits = find_hidden_unicode(text)
    if hits and not local_private:
        return f"[BLOCKED hidden Unicode {', '.join(hits[:3])}]", hits
    return text, hits


def _safe_error_title(
    raw_title: Any, *, local_private: bool = False, limit: int | None = None
) -> str:
    safe, hits = _redact_hidden_unicode(
        str(raw_title or ""), local_private=local_private
    )
    if hits and not local_private:
        return safe
    return safe[:limit] if limit is not None else safe


def resolve_target_uids(
    tokens: list[str],
    candidates: list[dict[str, Any]],
    *,
    local_private: bool = False,
) -> list[dict[str, Any]]:
    """Resolve short prefixes or full UIDs fail-closed against candidate reminders."""
    matched: list[dict[str, Any]] = []
    seen_uids: set[str] = set()
    for raw_tok in tokens:
        tok = raw_tok.strip()
        if not tok:
            continue
        if tok.lower().startswith("x-apple-reminder://"):
            tok = tok[len("x-apple-reminder://") :]
        exact = [it for it in candidates if str(it["uid"]).lower() == tok.lower()]
        if len(exact) == 1:
            hit = exact[0]
        else:
            norm_tok = re.sub(r"[^a-z0-9]", "", tok.lower())
            if len(norm_tok) < 6:
                raise ValidationError(
                    f"Reminder ID prefix '{raw_tok}' is too short (use at least 6 characters)."
                )
            hits = [
                it
                for it in candidates
                if clean_id_chars(str(it["uid"])).startswith(norm_tok)
            ]
            if not hits:
                raise ValidationError(
                    f"No reminder matching ID '{raw_tok}' found in allowed lists."
                )
            if len(hits) > 1:
                sample = ", ".join(
                    f"{clean_id_chars(str(h['uid']))[:8]} ({_safe_error_title(h.get('title', ''), local_private=local_private, limit=24)})"
                    for h in hits[:3]
                )
                raise ValidationError(
                    f"Ambiguous ID prefix '{raw_tok}' matches {len(hits)} reminders ({sample}); pass a longer ID."
                )
            hit = hits[0]
        uid = str(hit["uid"])
        if uid not in seen_uids:
            seen_uids.add(uid)
            matched.append(hit)
    if not matched:
        raise ValidationError("No reminder IDs supplied.")
    return matched


def _is_verified_cached_binary(candidate: Path, digest: str) -> Path | None:
    """Verify owner and 0o700/0o600 permissions before trusting any cached helper."""
    uid = os.getuid()
    try:
        dir_st = candidate.lstat()
    except OSError:
        return None
    if (
        not stat.S_ISDIR(dir_st.st_mode)
        or dir_st.st_uid != uid
        or (dir_st.st_mode & 0o077) != 0
    ):
        return None

    binary_path = candidate / "remctl"
    stamp_path = candidate / "remctl.sha256"
    try:
        bin_st = binary_path.lstat()
        stamp_st = stamp_path.lstat()
    except OSError:
        return None

    if (
        not stat.S_ISREG(bin_st.st_mode)
        or bin_st.st_uid != uid
        or (bin_st.st_mode & 0o077) != 0
        or (bin_st.st_mode & 0o100) == 0
    ):
        return None
    if (
        not stat.S_ISREG(stamp_st.st_mode)
        or stamp_st.st_uid != uid
        or (stamp_st.st_mode & 0o077) != 0
    ):
        return None
    try:
        if stamp_path.read_text(encoding="utf-8").strip() != digest:
            return None
    except (OSError, UnicodeDecodeError):
        return None
    return binary_path


def _prepare_secure_bin_dir(candidate: Path) -> Path | None:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        st = candidate.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            return None
        if (st.st_mode & 0o077) != 0:
            os.chmod(candidate, 0o700)
            st = candidate.lstat()
        if (
            not stat.S_ISDIR(st.st_mode)
            or st.st_uid != os.getuid()
            or (st.st_mode & 0o077) != 0
        ):
            return None
        probe = candidate / ".write_probe"
        fd = os.open(
            str(probe),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        os.close(fd)
        probe.unlink()
        return candidate
    except OSError:
        return None


def ensure_compiled_binary(
    swift_source: Path = SWIFT_SOURCE, bin_dir: Path | None = None
) -> Path:
    """Compile eventkit_helper.swift on macOS when missing or when source SHA-256 changes."""
    if sys.platform != "darwin":
        raise BackendError("Apple Reminders EventKit backend requires macOS.")
    if not swift_source.is_file():
        raise BackendError(f"Missing Swift helper source: {swift_source}")

    preferred = (
        bin_dir
        or Path(os.environ.get("SKILLKNOT_BIN_DIR", str(DEFAULT_BIN_DIR))).expanduser()
    )
    digest = hashlib.sha256(swift_source.read_bytes()).hexdigest()[:16]

    candidates = (
        (preferred,)
        if bin_dir is not None
        else (
            preferred,
            Path(tempfile.gettempdir()) / f"skillknot-remctl-{os.getuid()}",
        )
    )
    for candidate in candidates:
        verified = _is_verified_cached_binary(candidate, digest)
        if verified is not None:
            return verified

    target_dir = _prepare_secure_bin_dir(preferred)
    if target_dir is None and bin_dir is None:
        fallback = Path(tempfile.gettempdir()) / f"skillknot-remctl-{os.getuid()}"
        target_dir = _prepare_secure_bin_dir(fallback)
    if target_dir is None:
        raise BackendError(f"Cannot create secure binary directory at {preferred}")

    binary_path = target_dir / "remctl"
    stamp_path = target_dir / "remctl.sha256"
    mod_cache = target_dir / "swift-module-cache"
    mod_cache.mkdir(parents=True, exist_ok=True)

    fd, tmp_bin = tempfile.mkstemp(prefix=".remctl-", dir=str(target_dir))
    os.close(fd)
    try:
        try:
            proc = subprocess.run(
                [
                    "/usr/bin/swiftc",
                    "-O",
                    "-module-cache-path",
                    str(mod_cache),
                    "-framework",
                    "EventKit",
                    str(swift_source),
                    "-o",
                    tmp_bin,
                ],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackendError(
                "Timed out compiling EventKit helper with swiftc after 90s."
            ) from exc
        except OSError as exc:
            raise BackendError(f"Failed to run swiftc: {exc}") from exc
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "swiftc failed").strip()
            raise BackendError(f"Failed to compile EventKit helper: {err}")
        os.chmod(tmp_bin, 0o700)
        try:
            subprocess.run(
                ["/usr/bin/codesign", "-f", "-s", "-", tmp_bin],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise BackendError(f"Failed to codesign EventKit helper: {exc}") from exc
        os.replace(tmp_bin, binary_path)
        stamp_path.write_text(digest + "\n", encoding="utf-8")
        os.chmod(stamp_path, 0o600)
    finally:
        if os.path.exists(tmp_bin):
            try:
                os.unlink(tmp_bin)
            except OSError:
                pass
    return binary_path


def invoke_eventkit_backend(payload: dict[str, Any]) -> dict[str, Any]:
    binary = ensure_compiled_binary()
    try:
        proc = subprocess.run(
            [str(binary)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise BackendError(
            "EventKit helper timed out after 60s (first-run Reminders permission prompt or slow fetch). "
            "Check current reminder state before retrying any write."
        ) from exc
    except OSError as exc:
        raise BackendError(f"Failed to execute EventKit helper: {exc}") from exc
    raw = (proc.stdout or "").strip()
    if not raw:
        err = (proc.stderr or f"remctl exited {proc.returncode}").strip()
        raise BackendError(err)
    try:
        resp = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BackendError(f"Invalid JSON from EventKit helper: {raw[:200]}") from exc
    if not isinstance(resp, dict) or not resp.get("ok"):
        msg = (
            resp.get("error")
            if isinstance(resp, dict)
            else "Unknown EventKit helper failure"
        )
        raise BackendError(str(msg or "EventKit helper error"))
    return resp


def sanitize_record_for_output(
    item: dict[str, Any], short_id: str, *, local_private: bool = False
) -> dict[str, Any]:
    """Sanitize reminder text fields fail-closed against hidden Unicode payloads."""
    uid = str(item.get("uid") or "")
    title = str(item.get("title") or "")
    notes = str(item.get("notes") or "")
    url = str(item.get("url") or "")
    list_name = str(item.get("list") or "")

    safe_title, title_hits = _redact_hidden_unicode(title, local_private=local_private)
    safe_notes, note_hits = _redact_hidden_unicode(notes, local_private=local_private)
    url_hits = find_hidden_unicode(url)
    blocked_unicode = sorted(set(title_hits + note_hits + url_hits))
    safe_url = "" if (url_hits and not local_private) else url

    return {
        "id": short_id,
        "uid": uid,
        "jxa_id": f"x-apple-reminder://{uid}" if uid else "",
        "list": list_name,
        "title": safe_title,
        "notes": safe_notes,
        "has_notes": bool(notes.strip()),
        "url": safe_url,
        "completed": bool(item.get("completed")),
        "completion_date": str(item.get("completionDate") or ""),
        "due": str(item.get("due") or ""),
        "all_day": bool(item.get("allDay")),
        "priority": int(item.get("priority") or 0),
        "priority_badge": format_priority_badge(int(item.get("priority") or 0)),
        "recurrence": str(item.get("recurrence") or ""),
        "blocked_unicode": blocked_unicode,
    }


def matches_due_filter(
    due_str: str, due_filter: str, *, now: datetime.datetime | None = None
) -> bool:
    filt = (due_filter or "any").strip().lower()
    if filt in ("any", "all", ""):
        return True
    if filt == "none":
        return not due_str
    if not due_str:
        return False

    ref = now or datetime.datetime.now().astimezone()
    today = ref.date()
    day_part = due_str[:10]
    try:
        due_date = datetime.date.fromisoformat(day_part)
    except ValueError:
        return False

    if filt == "overdue":
        if "T" in due_str and len(due_str) >= 16:
            try:
                dt = datetime.datetime.fromisoformat(due_str).replace(tzinfo=ref.tzinfo)
                return dt < ref
            except ValueError:
                pass
        return due_date < today
    if filt == "today":
        return due_date <= today if False else due_date == today
    if filt == "due-or-overdue":
        return due_date <= today
    if filt == "tomorrow":
        return due_date == (today + datetime.timedelta(days=1))
    if filt == "7d":
        return today <= due_date <= (today + datetime.timedelta(days=7))
    raise ValidationError(
        f"Invalid --due filter '{due_filter}'. Expected any, overdue, today, due-or-overdue, tomorrow, 7d, or none."
    )


def format_compact_row(rec: dict[str, Any], *, include_notes: bool = False) -> str:
    box = "[x]" if rec["completed"] else "[ ]"
    due = rec["due"] if rec["due"] else "-"
    pri = rec["priority_badge"]
    extras: list[str] = []
    if rec["recurrence"]:
        extras.append(f"[{rec['recurrence']}]")
    if rec["url"]:
        extras.append("(+url)")
    if rec["has_notes"] and not include_notes:
        extras.append("(+note)")
    suffix = (" " + " ".join(extras)) if extras else ""
    line = f"{rec['id']} | {box} | {due:<16} | {pri:<2} | {rec['list']} | {rec['title']}{suffix}"
    if include_notes and rec["notes"]:
        snippet = rec["notes"].replace("\n", " / ")
        if len(snippet) > 160:
            snippet = snippet[:157] + "..."
        line += f"\n  note: {snippet}"
    return line


class RemindersService:
    """Deterministic policy-enforcing service shared by CLI and stdio MCP server."""

    def __init__(
        self,
        policy: ListPolicy,
        backend: Callable[[dict[str, Any]], dict[str, Any]] = invoke_eventkit_backend,
        *,
        local_private: bool = False,
        now: datetime.datetime | None = None,
    ) -> None:
        self.policy = policy
        self.backend = backend
        self.local_private = local_private
        self.now = now

    def _require_allowed_scope(self, requested_lists: list[str] | None) -> list[str]:
        if not self.policy.exists:
            raise PolicyError(
                f"Missing policy overlay at {self.policy.path}. "
                "Create it with YAML frontmatter defining cloud_lists before querying Reminders."
            )
        if requested_lists:
            resolved: list[str] = []
            seen: set[str] = set()
            for name in requested_lists:
                canon = self.policy.resolve_list(name, local_private=self.local_private)
                key = fold_name(canon)
                if key not in seen:
                    seen.add(key)
                    resolved.append(canon)
            return resolved

        allowed = self.policy.allowed_names(local_private=self.local_private)
        if not allowed:
            raise PolicyError(
                f"No allowed lists configured in {self.policy.path} (cloud_lists is empty)."
            )
        return allowed

    def list_calendars(self) -> dict[str, Any]:
        resp = self.backend({"action": "lists"})
        raw_lists = resp.get("lists") or []
        visible: list[dict[str, Any]] = []
        private_hidden = 0
        unclassified_hidden = 0

        for entry in raw_lists:
            title = str(entry.get("title") or "")
            open_count = int(entry.get("openCount") or 0)
            tier = self.policy.classify(title) if self.policy.exists else "unclassified"
            if tier == "cloud":
                visible.append(
                    {
                        "title": title,
                        "tier": "cloud",
                        "open_count": open_count,
                        "is_default": fold_name(title)
                        == fold_name(self.policy.default_list),
                    }
                )
            elif tier == "private":
                if self.local_private:
                    visible.append(
                        {
                            "title": title,
                            "tier": "private",
                            "open_count": open_count,
                            "is_default": fold_name(title)
                            == fold_name(self.policy.default_list),
                        }
                    )
                else:
                    private_hidden += 1
            else:
                if self.local_private:
                    visible.append(
                        {
                            "title": title,
                            "tier": "unclassified",
                            "open_count": open_count,
                            "is_default": False,
                        }
                    )
                else:
                    unclassified_hidden += 1

        return {
            "policy_path": str(self.policy.path),
            "policy_exists": self.policy.exists,
            "default_list": self.policy.visible_default_list(
                local_private=self.local_private
            ),
            "aliases": self.policy.visible_aliases(local_private=self.local_private),
            "routing_notes": self.policy.visible_notes(
                local_private=self.local_private
            ),
            "lists": visible,
            "private_hidden_count": private_hidden,
            "unclassified_hidden_count": unclassified_hidden,
        }

    def query(
        self,
        *,
        lists: list[str] | None = None,
        state: str = "open",
        due: str = "any",
        search: str = "",
        limit: int = 50,
    ) -> dict[str, Any]:
        scope = self._require_allowed_scope(lists)
        state_norm = (state or "open").strip().lower()
        if state_norm not in ("open", "completed", "all"):
            raise ValidationError("Invalid state. Expected open, completed, or all.")
        cap = max(1, min(int(limit), 500))

        resp = self.backend({"action": "query", "lists": scope, "state": state_norm})
        raw_items = [
            it
            for it in (resp.get("reminders") or [])
            if fold_name(str(it.get("list") or "")) in {fold_name(s) for s in scope}
        ]
        short_ids = assign_short_ids(raw_items)
        needle = search.strip().casefold()

        filtered: list[dict[str, Any]] = []
        for it in raw_items:
            due_str = str(it.get("due") or "")
            if not matches_due_filter(due_str, due, now=self.now):
                continue
            rec = sanitize_record_for_output(
                it,
                short_ids[str(it["uid"])],
                local_private=self.local_private,
            )
            if needle:
                hay = f"{rec['title']}\n{rec['notes']}\n{rec['list']}".casefold()
                if needle not in hay:
                    continue
            filtered.append(rec)

        filtered.sort(
            key=lambda r: (
                1 if r["completed"] else 0,
                0 if r["due"] else 1,
                r["due"],
                r["priority"] if r["priority"] > 0 else 99,
                r["title"].casefold(),
            )
        )
        total = len(filtered)
        sliced = filtered[:cap]
        return {
            "total_matched": total,
            "returned": len(sliced),
            "truncated": total > cap,
            "items": sliced,
        }

    def get_by_ids(
        self, ids: list[str], *, lists: list[str] | None = None
    ) -> list[dict[str, Any]]:
        scope = self._require_allowed_scope(lists)
        resp = self.backend({"action": "query", "lists": scope, "state": "all"})
        raw_items = [
            it
            for it in (resp.get("reminders") or [])
            if fold_name(str(it.get("list") or "")) in {fold_name(s) for s in scope}
        ]
        short_ids = assign_short_ids(raw_items)
        resolved = resolve_target_uids(ids, raw_items, local_private=self.local_private)
        return [
            sanitize_record_for_output(
                it, short_ids[str(it["uid"])], local_private=self.local_private
            )
            for it in resolved
        ]

    def add_items(
        self,
        specs: list[dict[str, Any]],
        *,
        create_list: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not self.policy.exists:
            raise PolicyError(
                f"Missing policy overlay at {self.policy.path}. Add cloud_lists before creating reminders."
            )
        if not specs:
            raise ValidationError("No reminder items provided to add.")

        prepared: list[dict[str, Any]] = []
        for spec in specs:
            title = str(spec.get("title") or "").strip()
            if not title:
                raise ValidationError("Reminder title cannot be empty.")
            assert_clean_input("title", title)
            notes = str(spec.get("notes") or "")
            assert_clean_input("notes", notes)
            url = str(spec.get("url") or "").strip()
            assert_clean_input("url", url)

            target_list = self.policy.resolve_list(
                spec.get("list"), local_private=self.local_private
            )
            due_raw = str(spec.get("due") or "").strip()
            due_obj = parse_due_spec(due_raw, now=self.now) if due_raw else None
            pri_raw = spec.get("priority")
            pri_val = parse_priority(pri_raw) if pri_raw not in (None, "") else 0
            rec_raw = str(spec.get("recur") or spec.get("recurrence") or "").strip()
            rec_obj = parse_recurrence(rec_raw) if rec_raw else None
            if rec_obj and not due_obj:
                raise ValidationError(
                    f"Reminder '{title}' sets recurrence '{rec_raw}' without a due date; set --due as well."
                )

            entry: dict[str, Any] = {
                "list": target_list,
                "title": title,
                "priority": pri_val,
            }
            if notes:
                entry["notes"] = notes
            if url:
                entry["url"] = url
            if due_obj:
                entry["due"] = due_obj
            if rec_obj:
                entry["recurrence"] = rec_obj
            prepared.append(entry)

        if dry_run:
            return {"dry_run": True, "affected": len(prepared), "planned": prepared}

        resp = self.backend(
            {
                "action": "add",
                "items": prepared,
                "createMissingLists": bool(create_list),
            }
        )
        created_raw = resp.get("reminders") or []
        short_ids = assign_short_ids(created_raw)
        items = [
            sanitize_record_for_output(
                it, short_ids[str(it["uid"])], local_private=self.local_private
            )
            for it in created_raw
        ]
        return {"dry_run": False, "affected": len(items), "items": items}

    def update_items(
        self,
        ids: list[str],
        patch: dict[str, Any],
        *,
        lists: list[str] | None = None,
        create_list: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        scope = self._require_allowed_scope(lists)
        resp = self.backend({"action": "query", "lists": scope, "state": "all"})
        raw_items = [
            it
            for it in (resp.get("reminders") or [])
            if fold_name(str(it.get("list") or "")) in {fold_name(s) for s in scope}
        ]
        short_ids = assign_short_ids(raw_items)
        targets = resolve_target_uids(ids, raw_items, local_private=self.local_private)
        mutation_template: dict[str, Any] = {}
        if patch.get("title") is not None:
            title = str(patch["title"]).strip()
            if not title:
                raise ValidationError("Reminder title cannot be empty.")
            assert_clean_input("title", title)
            mutation_template["title"] = title
        if patch.get("clear_notes"):
            mutation_template["clearNotes"] = True
        elif patch.get("notes") is not None:
            notes = str(patch["notes"])
            assert_clean_input("notes", notes)
            mutation_template["notes"] = notes
        if patch.get("clear_url"):
            mutation_template["clearUrl"] = True
        elif patch.get("url") is not None:
            url = str(patch["url"]).strip()
            assert_clean_input("url", url)
            mutation_template["url"] = url
        if patch.get("clear_due"):
            mutation_template["clearDue"] = True
        elif patch.get("due"):
            mutation_template["due"] = parse_due_spec(str(patch["due"]), now=self.now)
        if patch.get("priority") not in (None, ""):
            mutation_template["priority"] = parse_priority(patch["priority"])
        if patch.get("recur") not in (None, ""):
            rec_obj = parse_recurrence(str(patch["recur"]))
            if rec_obj is None:
                mutation_template["clearRecurrence"] = True
            else:
                mutation_template["recurrence"] = rec_obj
        if patch.get("to_list"):
            mutation_template["toList"] = self.policy.resolve_list(
                str(patch["to_list"]), local_private=self.local_private
            )
        if patch.get("completed") is not None:
            mutation_template["completed"] = bool(patch["completed"])

        if not mutation_template:
            raise ValidationError("No fields specified to update.")

        mutations: list[dict[str, Any]] = []
        for target in targets:
            has_existing_due = bool(target.get("due"))
            will_have_due = (
                False
                if mutation_template.get("clearDue")
                else ("due" in mutation_template or has_existing_due)
            )
            if "recurrence" in mutation_template and not will_have_due:
                safe_title = _safe_error_title(
                    target.get("title", ""), local_private=self.local_private
                )
                raise ValidationError(
                    f"Cannot set recurrence on '{safe_title}' without a due date."
                )
            entry = dict(mutation_template)
            entry["uid"] = str(target["uid"])
            mutations.append(entry)

        if dry_run:
            preview = [
                sanitize_record_for_output(
                    t, short_ids[str(t["uid"])], local_private=self.local_private
                )
                for t in targets
            ]
            return {
                "dry_run": True,
                "affected": len(mutations),
                "targets": preview,
                "patch": mutation_template,
            }

        upd_resp = self.backend(
            {
                "action": "update",
                "lists": scope,
                "items": mutations,
                "createMissingLists": bool(create_list),
            }
        )
        updated_raw = upd_resp.get("reminders") or []
        upd_ids = assign_short_ids(raw_items + updated_raw)
        items = [
            sanitize_record_for_output(
                it, upd_ids[str(it["uid"])], local_private=self.local_private
            )
            for it in updated_raw
        ]
        return {"dry_run": False, "affected": len(items), "items": items}

    def delete_items(
        self,
        ids: list[str],
        *,
        lists: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        scope = self._require_allowed_scope(lists)
        resp = self.backend({"action": "query", "lists": scope, "state": "all"})
        raw_items = [
            it
            for it in (resp.get("reminders") or [])
            if fold_name(str(it.get("list") or "")) in {fold_name(s) for s in scope}
        ]
        short_ids = assign_short_ids(raw_items)
        targets = resolve_target_uids(ids, raw_items, local_private=self.local_private)
        preview = [
            sanitize_record_for_output(
                t, short_ids[str(t["uid"])], local_private=self.local_private
            )
            for t in targets
        ]
        if dry_run:
            return {"dry_run": True, "affected": len(preview), "items": preview}

        self.backend(
            {
                "action": "delete",
                "lists": scope,
                "targetUids": [str(t["uid"]) for t in targets],
            }
        )
        return {"dry_run": False, "affected": len(preview), "items": preview}


def print_script_report(status: str, summary: str, next_steps: list[str]) -> None:
    print()
    print("=== SCRIPT REPORT ===")
    print(f"Status: {status}")
    print(f"Summary: {summary}")
    print("Consider next (for agent):")
    for step in next_steps:
        print(f"- {step}")
    print("=====================")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fail-closed Apple Reminders CLI backed by EventKit and apple-reminders.md."
    )
    parser.add_argument(
        "--policy",
        help="Path to apple-reminders.md overlay (default ~/.config/skillknot/apple-reminders.md)",
    )
    parser.add_argument(
        "--local-private",
        action="store_true",
        help="Local-only model flag unlocking private_lists (never use when backed by a hosted/cloud model, even in a local terminal)",
    )
    parser.add_argument(
        "--json", action="store_true", help="Emit machine-readable JSON only"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="Suppress SCRIPT REPORT footer"
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("lists", help="Show allowed Apple Reminders lists and open counts")
    sub.add_parser("policy", help="Verify and display parsed list-policy summary")

    p_query = sub.add_parser("query", help="List and filter reminders in allowed lists")
    p_query.add_argument(
        "--list",
        action="append",
        dest="lists",
        help="Filter to list name or alias (repeatable)",
    )
    p_query.add_argument(
        "--state", default="open", choices=["open", "completed", "all"]
    )
    p_query.add_argument(
        "--due",
        default="any",
        help="any | overdue | today | due-or-overdue | tomorrow | 7d | none",
    )
    p_query.add_argument("--search", default="", help="Case-insensitive text search")
    p_query.add_argument(
        "--notes", action="store_true", help="Include note snippets in compact output"
    )
    p_query.add_argument("--limit", type=int, default=50)

    p_get = sub.add_parser("get", help="Show full details for one or more reminder IDs")
    p_get.add_argument("ids", nargs="+", help="6-char ID prefix(es) or full UID(s)")
    p_get.add_argument("--list", action="append", dest="lists")

    p_add = sub.add_parser("add", help="Add one reminder or a JSON batch")
    p_add.add_argument("--title", help="Reminder title")
    p_add.add_argument("--list", help="Target list name or alias")
    p_add.add_argument("--due", help="YYYY-MM-DD | YYYY-MM-DDTHH:MM | today | tomorrow")
    p_add.add_argument("--priority", help="none | high | medium | low")
    p_add.add_argument(
        "--recur", help="daily | weekly | biweekly | monthly | yearly | every:N:unit"
    )
    p_add.add_argument("--notes", help="Notes / body text")
    p_add.add_argument("--url", help="Attached URL")
    p_add.add_argument(
        "--batch-json",
        help="Path to JSON array of items (or '-' for stdin) for single-commit batch add",
    )
    p_add.add_argument(
        "--create-list",
        action="store_true",
        help="Create the Apple Reminders list if it is in cloud_lists but missing in EventKit",
    )
    p_add.add_argument("--dry-run", action="store_true")

    p_upd = sub.add_parser("update", help="Update fields on one or more reminder IDs")
    p_upd.add_argument("ids", nargs="+", help="6-char ID prefix(es) or full UID(s)")
    p_upd.add_argument("--list", action="append", dest="lists")
    p_upd.add_argument("--title")
    p_upd.add_argument("--due")
    p_upd.add_argument("--clear-due", action="store_true")
    p_upd.add_argument("--priority")
    p_upd.add_argument("--recur")
    p_upd.add_argument("--notes")
    p_upd.add_argument("--clear-notes", action="store_true")
    p_upd.add_argument("--url")
    p_upd.add_argument("--clear-url", action="store_true")
    p_upd.add_argument("--to-list", help="Move reminder(s) to another allowed list")
    p_upd.add_argument("--create-list", action="store_true")
    p_upd.add_argument("--dry-run", action="store_true")

    p_comp = sub.add_parser("complete", help="Mark one or more reminder IDs complete")
    p_comp.add_argument("ids", nargs="+", help="6-char ID prefix(es) or full UID(s)")
    p_comp.add_argument("--list", action="append", dest="lists")
    p_comp.add_argument(
        "--undo", action="store_true", help="Mark incomplete instead of complete"
    )
    p_comp.add_argument("--dry-run", action="store_true")

    p_del = sub.add_parser("delete", help="Delete one or more reminder IDs")
    p_del.add_argument("ids", nargs="+", help="6-char ID prefix(es) or full UID(s)")
    p_del.add_argument("--list", action="append", dest="lists")
    p_del.add_argument("--dry-run", action="store_true")

    return parser


def main(
    argv: list[str] | None = None,
    *,
    backend: Callable[[dict[str, Any]], dict[str, Any]] = invoke_eventkit_backend,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    policy_path = Path(args.policy).expanduser() if args.policy else None

    try:
        policy = load_policy(policy_path)
        svc = RemindersService(
            policy, backend=backend, local_private=bool(args.local_private)
        )

        if args.command == "policy":
            allowed_cloud = policy.allowed_names(local_private=False)
            visible_default = policy.visible_default_list(
                local_private=svc.local_private
            )
            visible_aliases = policy.visible_aliases(local_private=svc.local_private)
            visible_notes = policy.visible_notes(local_private=svc.local_private)
            data = {
                "policy_path": str(policy.path),
                "exists": policy.exists,
                "default_list": visible_default,
                "cloud_lists": allowed_cloud,
                "private_lists_count": len(policy.private_lists),
                "aliases": visible_aliases,
                "has_notes": bool(visible_notes),
                "routing_notes": visible_notes,
            }
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            print(
                f"policy: {policy.path} ({'present' if policy.exists else 'missing'})"
            )
            print(f"default_list: {visible_default or '-'}")
            print(
                f"cloud_lists ({len(allowed_cloud)}): {', '.join(allowed_cloud) or '-'}"
            )
            print(f"private_lists: {len(policy.private_lists)} configured")
            if visible_aliases:
                pairs = ", ".join(
                    f"{k}->{v}" for k, v in sorted(visible_aliases.items())
                )
                print(f"aliases: {pairs}")
            if visible_notes:
                print("routing_notes:")
                for nline in visible_notes.splitlines():
                    print(f"  {nline}")
            if not args.quiet:
                status = "OK" if policy.exists and allowed_cloud else "WARN"
                next_step = (
                    "Run 'query' or 'lists' to inspect allowed reminders."
                    if allowed_cloud
                    else f"Add at least one list under cloud_lists in {policy.path}."
                )
                print_script_report(
                    status,
                    f"{len(allowed_cloud)} cloud list(s), {len(policy.private_lists)} private list(s).",
                    [next_step],
                )
            return 0

        if args.command == "lists":
            res = svc.list_calendars()
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            for entry in res["lists"]:
                star = "*" if entry["is_default"] else " "
                print(
                    f"{star} {entry['tier']:<12} | {entry['open_count']:>3} open | {entry['title']}"
                )
            if res["private_hidden_count"]:
                print(f"  [hidden: {res['private_hidden_count']} private list(s)]")
            if res["unclassified_hidden_count"]:
                print(
                    f"  [hidden: {res['unclassified_hidden_count']} unclassified list(s) — add to cloud_lists or private_lists in {policy.path}]"
                )
            if not args.quiet:
                print_script_report(
                    "OK",
                    f"{len(res['lists'])} visible list(s), {res['private_hidden_count']} private hidden, {res['unclassified_hidden_count']} unclassified hidden.",
                    [
                        "Query open items with 'query' or add safe lists to apple-reminders.md."
                    ],
                )
            return 0

        if args.command == "query":
            res = svc.query(
                lists=args.lists,
                state=args.state,
                due=args.due,
                search=args.search,
                limit=args.limit,
            )
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            for rec in res["items"]:
                print(format_compact_row(rec, include_notes=bool(args.notes)))
            if not res["items"]:
                print("(no matching reminders)")
            if not args.quiet:
                trunc = (
                    f" (truncated to {res['returned']} of {res['total_matched']})"
                    if res["truncated"]
                    else ""
                )
                print_script_report(
                    "OK",
                    f"Returned {res['returned']} reminder(s){trunc}.",
                    [
                        "Use 6-char ID prefixes with 'get', 'update', 'complete', or 'delete'."
                    ],
                )
            return 0

        if args.command == "get":
            items = svc.get_by_ids(args.ids, lists=args.lists)
            if args.json:
                print(json.dumps({"items": items}, indent=2))
                return 0
            for rec in items:
                print(format_compact_row(rec, include_notes=False))
                print(f"  uid: {rec['uid']}")
                if rec["url"]:
                    print(f"  url: {rec['url']}")
                if rec["notes"]:
                    for nline in rec["notes"].splitlines():
                        print(f"  note: {nline}")
            if not args.quiet:
                print_script_report(
                    "OK",
                    f"Fetched full details for {len(items)} reminder(s).",
                    ["Pass exact ID prefixes to 'update', 'complete', or 'delete'."],
                )
            return 0

        if args.command == "add":
            specs: list[dict[str, Any]] = []
            if args.batch_json:
                raw_batch = (
                    sys.stdin.read()
                    if args.batch_json == "-"
                    else Path(args.batch_json).read_text(encoding="utf-8")
                )
                loaded = json.loads(raw_batch)
                if not isinstance(loaded, list):
                    raise ValidationError("--batch-json must contain a JSON array.")
                specs.extend(loaded)
            elif args.title:
                specs.append(
                    {
                        "title": args.title,
                        "list": args.list,
                        "due": args.due,
                        "priority": args.priority,
                        "recur": args.recur,
                        "notes": args.notes,
                        "url": args.url,
                    }
                )
            else:
                raise ValidationError("Provide --title or --batch-json.")

            res = svc.add_items(
                specs,
                create_list=bool(args.create_list),
                dry_run=bool(args.dry_run),
            )
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            if res["dry_run"]:
                for p in res["planned"]:
                    print(f"[dry-run add] {p['list']} | {p['title']}")
            else:
                for rec in res["items"]:
                    print(format_compact_row(rec))
            if not args.quiet:
                verb = "Validated dry-run add for" if res["dry_run"] else "Added"
                print_script_report(
                    "OK",
                    f"{verb} {res['affected']} reminder(s).",
                    ["Verify due dates or recurrence in compact output above."],
                )
            return 0

        if args.command == "update":
            patch = {
                "title": args.title,
                "due": args.due,
                "clear_due": args.clear_due,
                "priority": args.priority,
                "recur": args.recur,
                "notes": args.notes,
                "clear_notes": args.clear_notes,
                "url": args.url,
                "clear_url": args.clear_url,
                "to_list": args.to_list,
            }
            res = svc.update_items(
                args.ids,
                patch,
                lists=args.lists,
                create_list=bool(args.create_list),
                dry_run=bool(args.dry_run),
            )
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            shown = res["targets"] if res["dry_run"] else res["items"]
            prefix = "[dry-run update] " if res["dry_run"] else ""
            for rec in shown:
                print(prefix + format_compact_row(rec))
            if not args.quiet:
                verb = "Previewed update for" if res["dry_run"] else "Updated"
                print_script_report(
                    "OK",
                    f"{verb} {res['affected']} reminder(s).",
                    [
                        "Re-run without --dry-run to apply."
                        if res["dry_run"]
                        else "Done."
                    ],
                )
            return 0

        if args.command == "complete":
            res = svc.update_items(
                args.ids,
                {"completed": not bool(args.undo)},
                lists=args.lists,
                dry_run=bool(args.dry_run),
            )
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            shown = res["targets"] if res["dry_run"] else res["items"]
            prefix = "[dry-run] " if res["dry_run"] else ""
            for rec in shown:
                print(prefix + format_compact_row(rec))
            if not args.quiet:
                state_word = "incomplete" if args.undo else "complete"
                verb = "Previewed marking" if res["dry_run"] else "Marked"
                print_script_report(
                    "OK",
                    f"{verb} {res['affected']} reminder(s) {state_word}.",
                    ["Use 'complete --undo <id>' if an item needs to be reopened."],
                )
            return 0

        if args.command == "delete":
            res = svc.delete_items(
                args.ids, lists=args.lists, dry_run=bool(args.dry_run)
            )
            if args.json:
                print(json.dumps(res, indent=2))
                return 0
            prefix = "[dry-run delete] " if res["dry_run"] else "[deleted] "
            for rec in res["items"]:
                print(prefix + format_compact_row(rec))
            if not args.quiet:
                verb = "Previewed deleting" if res["dry_run"] else "Deleted"
                print_script_report(
                    "OK",
                    f"{verb} {res['affected']} reminder(s).",
                    [
                        "Confirm target titles and re-run without --dry-run."
                        if res["dry_run"]
                        else "Deletion committed in EventKit."
                    ],
                )
            return 0

        return 1

    except (PolicyError, ValidationError, BackendError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
            if not args.quiet:
                print_script_report(
                    "FAIL (exit 1)",
                    str(exc),
                    [
                        "Check ~/.config/skillknot/apple-reminders.md allowlist, ID prefix, or arguments and retry."
                    ],
                )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
