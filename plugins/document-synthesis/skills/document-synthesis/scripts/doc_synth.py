#!/usr/bin/env python3
"""Deterministic preflight, wave checkpointing, citation verification, and low-trust
synthesis rendering for multi-document batches.

Standard library only. Zero network calls. Read-only on input folders; writes only inside
the caller-supplied --out-dir directory.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import unicodedata
import zlib
from pathlib import Path

DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_DOC_CHARS = 24_000
DEFAULT_WAVE_SIZE = 10
MAX_PDF_INFLATE_BYTES = 4 * 1024 * 1024
MAX_PDF_STREAMS = 400
MAX_SPANS_PER_DOC = 120
UTC = datetime.timezone(datetime.timedelta(0))

TEXT_EXTENSIONS = {
    ".md": "note",
    ".txt": "note",
    ".rst": "note",
    ".log": "note",
    ".csv": "statement",
    ".tsv": "statement",
    ".json": "data",
    ".eml": "email",
}
OCR_PENDING_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".heic"}
SKIP_DIR_NAMES = {
    ".git",
    ".cache",
    "node_modules",
    "_quarantine",
    "_duplicates",
    "__pycache__",
}
IGNORED_SUFFIXES = (".tmp", ".part", ".swp", ".crdownload")

PRIVATE_PATH_MARKERS = {
    "private",
    "secret",
    "secrets",
    "quarantine",
    "tier1",
    "tier1_private",
    "confidential",
    "restricted",
    "credentials",
    "passport",
}
PRIVATE_META_MARKERS = {
    "private",
    "tier1",
    "tier1_private",
    "confidential",
    "secret",
    "restricted",
    "personal",
    "internal",
}
HIDDEN_CHAR_RE = re.compile(
    r"[\U000E0000-\U000E007F\u202A-\u202E\u2066-\u2069\U000E0100-\U000E01EF]"
)
ZWJ = "\u200d"


def has_hidden_chars(text: str) -> bool:
    """Return True if text contains hidden Unicode format, tag, bidi, or VS-supplement chars."""
    if HIDDEN_CHAR_RE.search(text):
        return True
    return any(ch != ZWJ and unicodedata.category(ch) == "Cf" for ch in text)


class PrivacyBlockError(Exception):
    """Raised when fail-closed privacy or hidden-character checks trigger."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def utc_now_iso() -> str:
    return datetime.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_json(path: Path, payload: object) -> None:
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def path_has_private_marker(rel_path: Path) -> str | None:
    parts = [p.lower() for p in rel_path.parts]
    for part in parts:
        tokens = [t for t in re.split(r"[^a-z0-9_]+", part) if t]
        for token in tokens:
            if token in PRIVATE_PATH_MARKERS:
                return f"path segment '{part}' matches private marker '{token}'"
    return None


def parse_frontmatter_entries(text: str) -> list[tuple[str, str]]:
    cleaned = text.lstrip("\ufeff")
    match = re.match(r"^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)", cleaned)
    if not match:
        return []
    entries: list[tuple[str, str]] = []
    for raw_line in match.group(1).splitlines():
        kv = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.+?)\s*$", raw_line)
        if not kv:
            continue
        key = kv.group(1).lower()
        val = re.sub(r"\s+#.*$", "", kv.group(2)).strip().strip("\"'").lower()
        entries.append((key, val))
    return entries


def detect_text_privacy_marker(text: str, kind: str) -> str | None:
    class_key = "classification"
    if kind == "email":
        head = re.split(r"\r?\n\r?\n", text, maxsplit=1)[0][:4000]
        for raw_line in head.splitlines():
            kv = re.match(r"^(x-[a-z-]+)\s*:\s*(.+?)\s*$", raw_line, re.IGNORECASE)
            if not kv:
                continue
            key = kv.group(1).lower()
            val = kv.group(2).strip().lower()
            if (key == "x-privacy-tier" and val == "tier1_private") or (
                key == "x-tk-zone" and val == "private"
            ):
                return f"email header {key}={val}"
            if key == f"x-{class_key}" and val in PRIVATE_META_MARKERS:
                return f"email header {key}={val}"
        return None

    for key, val in parse_frontmatter_entries(text):
        if (key == "privacy_tier" and val == "tier1_private") or (
            key in {"zone", "tk_zone"} and val == "private"
        ):
            return f"frontmatter {key}={val}"
        if key == class_key and val in PRIVATE_META_MARKERS:
            return f"frontmatter {key}={val}"
    return None


def _unescape_pdf_literal(raw: str) -> str:
    escape_map = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
        "(": "(",
        ")": ")",
        "\\": "\\",
    }
    out: list[str] = []
    i = 0
    while i < len(raw):
        if raw[i] != "\\":
            out.append(raw[i])
            i += 1
            continue
        i += 1
        if i >= len(raw):
            break
        nxt = raw[i]
        if nxt in escape_map:
            out.append(escape_map[nxt])
            i += 1
        elif nxt in ("\r", "\n"):
            if nxt == "\r" and i + 1 < len(raw) and raw[i + 1] == "\n":
                i += 2
            else:
                i += 1
        elif "0" <= nxt <= "7":
            oct_digits = nxt
            i += 1
            for _ in range(2):
                if i < len(raw) and "0" <= raw[i] <= "7":
                    oct_digits += raw[i]
                    i += 1
                else:
                    break
            out.append(chr(int(oct_digits, 8) & 0xFF))
        else:
            out.append(nxt)
            i += 1
    return "".join(out)


def _decode_pdf_hex(hex_str: str) -> str:
    clean = re.sub(r"\s+", "", hex_str)
    if not clean:
        return ""
    if len(clean) % 2 == 1:
        clean += "0"
    try:
        raw = bytes.fromhex(clean)
    except ValueError:
        return ""
    if len(raw) >= 2 and raw[0] == 0xFE and raw[1] == 0xFF:
        return raw[2:].decode("utf-16-be", errors="ignore")
    return raw.decode("latin1")


def _extract_pdf_stream_text(stream_text: str) -> str:
    lines: list[str] = []
    for match in re.finditer(r"\bBT\b([\s\S]*?)\bET\b", stream_text):
        block = match.group(1)
        parts: list[str] = []
        i = 0
        while i < len(block):
            ch = block[i]
            if ch == "(":
                depth = 1
                j = i + 1
                while j < len(block) and depth > 0:
                    if block[j] == "\\":
                        j += 2
                    elif block[j] == "(":
                        depth += 1
                        j += 1
                    elif block[j] == ")":
                        depth -= 1
                        j += 1
                    else:
                        j += 1
                parts.append(_unescape_pdf_literal(block[i + 1 : j - 1]))
                i = j
            elif ch == "<" and i + 1 < len(block) and block[i + 1] != "<":
                end = block.find(">", i + 1)
                if end < 0:
                    break
                hex_part = block[i + 1 : end]
                if re.fullmatch(r"[0-9A-Fa-f\s]+", hex_part):
                    parts.append(_decode_pdf_hex(hex_part))
                i = end + 1
            elif ch == "T" and i + 1 < len(block) and block[i + 1] in ("*", "d", "D"):
                parts.append("\n")
                i += 2
            else:
                i += 1
        joined = re.sub(
            r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "".join(parts))
        ).strip()
        if joined:
            lines.append(joined)
    return "\n".join(lines).strip()


def extract_pdf_text_basic(buf: bytes) -> list[dict[str, object]]:
    """Zero-dependency extractor for simple raw/FlateDecode digital PDFs."""
    if not buf.startswith(b"%PDF-"):
        return []
    latin = buf.decode("latin1")
    pages: list[dict[str, object]] = []
    cursor = 0
    stream_count = 0
    while cursor < len(latin) and stream_count < MAX_PDF_STREAMS:
        start_idx = latin.find("stream", cursor)
        if start_idx < 0:
            break
        prev = latin[start_idx - 1] if start_idx > 0 else "\n"
        if prev.isalnum():
            cursor = start_idx + 6
            continue
        data_start = start_idx + 6
        if latin[data_start : data_start + 2] == "\r\n":
            data_start += 2
        elif latin[data_start : data_start + 1] in ("\n", "\r"):
            data_start += 1
        else:
            cursor = start_idx + 6
            continue
        end_idx = latin.find("endstream", data_start)
        if end_idx < 0:
            break
        stream_count += 1
        dict_window = latin[max(0, start_idx - 400) : start_idx]
        is_flate = "/FlateDecode" in dict_window
        raw_slice = buf[data_start:end_idx]
        decoded: bytes | None = raw_slice
        if is_flate:
            decoded = None
            for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
                try:
                    decomp = zlib.decompressobj(wbits)
                    out = decomp.decompress(raw_slice, MAX_PDF_INFLATE_BYTES)
                    decoded = out
                    break
                except zlib.error:
                    continue
        if decoded:
            text = _extract_pdf_stream_text(decoded.decode("latin1"))
            if text:
                pages.append({"page": len(pages) + 1, "text": text})
        cursor = end_idx + 9
    return pages


def build_text_spans(
    text: str,
    *,
    source_file: str,
    digest: str,
    page: int | None = None,
    max_spans: int = MAX_SPANS_PER_DOC,
) -> tuple[list[dict[str, object]], bool]:
    lines = text.splitlines()
    spans: list[dict[str, object]] = []
    start: int | None = None
    buf: list[str] = []

    def flush(end_line: int) -> None:
        nonlocal start, buf
        if start is None:
            return
        excerpt = "\n".join(buf)
        first_line = next((line.strip() for line in buf if line.strip()), "")
        page_tag = f"p{page}_" if page is not None else ""
        span_id = f"sp_{digest[:8]}_{page_tag}{len(spans) + 1}"
        span: dict[str, object] = {
            "span_id": span_id,
            "source_file": source_file,
            "start_line": start,
            "end_line": end_line,
            "excerpt_sha256": sha256_hex(excerpt.encode("utf-8")),
            "label": first_line[:80],
            "text": excerpt,
        }
        if page is not None:
            span["page"] = page
        spans.append(span)
        start = None
        buf = []

    for idx, line in enumerate(lines):
        if not line.strip():
            flush(idx)
            continue
        if start is None:
            start = idx + 1
        buf.append(line)
    flush(len(lines))

    if not spans and text.strip():
        spans.append(
            {
                "span_id": f"sp_{digest[:8]}_1",
                "source_file": source_file,
                "start_line": 1,
                "end_line": max(1, len(lines)),
                "excerpt_sha256": sha256_hex(text.encode("utf-8")),
                "label": text.strip().splitlines()[0][:80],
                "text": text,
            }
        )

    truncated = len(spans) > max_spans
    return spans[:max_spans], truncated


def is_dense_document(text: str, kind: str) -> bool:
    if kind == "pdf" or len(text) > 12_000:
        return True
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    numeric_or_table = sum(
        1
        for line in lines
        if "|" in line or line.count(",") >= 3 or sum(c.isdigit() for c in line) >= 8
    )
    return (numeric_or_table / len(lines)) >= 0.25


def scan_existing_vault_sources(
    input_dir: Path,
    *,
    zone: str,
    topic_filter: str | None = None,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
]:
    """Read already-ingested reference records from a <zone>/sources/ directory."""
    sources_dir = input_dir / "sources"
    docs: list[dict[str, object]] = []
    pending_ocr: list[dict[str, object]] = []
    blocked_privacy: list[dict[str, object]] = []
    blocked_hidden: list[dict[str, object]] = []

    for rec_path in sorted(sources_dir.glob("*.json")):
        if rec_path.is_symlink() or rec_path.name.startswith("."):
            continue
        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict) or not rec.get("id"):
            continue
        if topic_filter and rec.get("topic") != topic_filter:
            continue

        privacy_tier = str(rec.get("control", {}).get("privacy_tier", "")).lower()
        if zone == "research" and privacy_tier == "tier1_private":
            blocked_privacy.append(
                {
                    "file": str(rec_path.relative_to(input_dir)),
                    "reason": "control.privacy_tier=tier1_private",
                }
            )
            continue

        source_id = str(rec["id"])
        title = str(rec.get("title") or rec.get("name") or source_id)
        intake_meta = rec.get("properties", {}).get("intake", {})
        kind = str(intake_meta.get("kind") or "note")
        digest = str(
            rec.get("control", {}).get("sha256")
            or intake_meta.get("sha256")
            or sha256_hex(source_id.encode())
        )
        reps = (
            rec.get("representations", {})
            if isinstance(rec.get("representations"), dict)
            else {}
        )

        full_text = ""
        text_rel = reps.get("text")
        if isinstance(text_rel, str) and text_rel:
            candidate = (input_dir / text_rel).resolve()
            if input_dir.resolve() in candidate.parents and candidate.is_file():
                try:
                    full_text = candidate.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    full_text = ""
        if not full_text and isinstance(rec.get("note"), str):
            full_text = rec["note"]

        if full_text and has_hidden_chars(full_text):
            blocked_hidden.append(
                {
                    "file": str(rec_path.relative_to(input_dir)),
                    "reason": "hidden Unicode control characters",
                }
            )
            continue

        if not full_text.strip():
            pending_ocr.append(
                {
                    "source_id": source_id,
                    "file": str(
                        reps.get("original") or rec_path.relative_to(input_dir)
                    ),
                    "kind": kind,
                    "reason": str(
                        intake_meta.get("extract_status") or "no_extracted_text"
                    ),
                }
            )
            continue

        raw_spans = rec.get("spans") if isinstance(rec.get("spans"), list) else []
        spans: list[dict[str, object]] = []
        lines = full_text.splitlines()
        for sp in raw_spans:
            if not isinstance(sp, dict) or not sp.get("span_id"):
                continue
            s_line = int(sp.get("start_line") or 1)
            e_line = int(sp.get("end_line") or min(len(lines), s_line + 20))
            excerpt = (
                "\n".join(lines[max(0, s_line - 1) : max(s_line, e_line)])
                if lines
                else ""
            )
            spans.append(
                {
                    "span_id": str(sp["span_id"]),
                    "source_file": str(
                        sp.get("source_file") or text_rel or rec_path.name
                    ),
                    "start_line": s_line,
                    "end_line": e_line,
                    "label": str(sp.get("label") or "")[:80],
                    "text": excerpt,
                }
            )
        if not spans:
            spans, _ = build_text_spans(
                full_text,
                source_file=str(text_rel or rec_path.name),
                digest=digest,
            )

        docs.append(
            {
                "source_id": source_id,
                "title": title,
                "relative_path": str(
                    reps.get("original") or rec_path.relative_to(input_dir)
                ),
                "kind": kind,
                "sha256": digest,
                "char_count": len(full_text),
                "dense_hint": is_dense_document(full_text, kind),
                "spans": spans,
            }
        )

    return docs, pending_ocr, blocked_privacy, blocked_hidden


def scan_raw_folder(
    input_dir: Path,
    *,
    zone: str,
    max_file_bytes: int,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
]:
    docs: list[dict[str, object]] = []
    pending_ocr: list[dict[str, object]] = []
    skipped: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []
    blocked_privacy: list[dict[str, object]] = []
    blocked_hidden: list[dict[str, object]] = []
    seen_sha: dict[str, str] = {}

    if zone == "research":
        root_marker = path_has_private_marker(Path(input_dir.name))
        if root_marker:
            blocked_privacy.append({"file": input_dir.name, "reason": root_marker})
            return (
                docs,
                pending_ocr,
                skipped,
                duplicates,
                blocked_privacy,
                blocked_hidden,
            )

    for current_root, dir_names, file_names in os.walk(input_dir, followlinks=False):
        dir_names[:] = sorted(
            d for d in dir_names if not d.startswith(".") and d not in SKIP_DIR_NAMES
        )
        root_path = Path(current_root)
        for fname in sorted(file_names):
            if fname.startswith(".") or fname.lower().endswith(IGNORED_SUFFIXES):
                continue
            fpath = root_path / fname
            rel = fpath.relative_to(input_dir)
            if fpath.is_symlink():
                skipped.append({"file": rel.as_posix(), "reason": "symlink"})
                continue
            if zone == "research":
                marker = path_has_private_marker(rel)
                if marker:
                    blocked_privacy.append({"file": rel.as_posix(), "reason": marker})
                    continue

            try:
                stat = fpath.stat()
            except OSError as exc:
                skipped.append({"file": rel.as_posix(), "reason": f"stat_error: {exc}"})
                continue
            if stat.st_size == 0:
                skipped.append({"file": rel.as_posix(), "reason": "empty_file"})
                continue
            if stat.st_size > max_file_bytes:
                skipped.append(
                    {
                        "file": rel.as_posix(),
                        "reason": f"oversized ({stat.st_size} bytes)",
                    }
                )
                continue

            ext = fpath.suffix.lower()
            if ext in OCR_PENDING_EXTENSIONS:
                pending_ocr.append(
                    {
                        "file": rel.as_posix(),
                        "kind": "image",
                        "reason": "requires_ocr",
                    }
                )
                continue
            if ext not in TEXT_EXTENSIONS and ext != ".pdf":
                skipped.append(
                    {
                        "file": rel.as_posix(),
                        "reason": f"unsupported_extension ({ext or 'none'})",
                    }
                )
                continue

            buf = fpath.read_bytes()
            digest = sha256_hex(buf)
            if digest in seen_sha:
                duplicates.append(
                    {
                        "file": rel.as_posix(),
                        "duplicate_of": seen_sha[digest],
                        "sha256": digest,
                    }
                )
                continue

            source_id = f"ref_{digest[:12]}"
            if ext == ".pdf":
                pages = extract_pdf_text_basic(buf)
                if not pages:
                    pending_ocr.append(
                        {
                            "source_id": source_id,
                            "file": rel.as_posix(),
                            "kind": "pdf",
                            "reason": "pdf_no_embedded_text_or_unsupported_encoding",
                        }
                    )
                    continue
                all_spans: list[dict[str, object]] = []
                combined_parts: list[str] = []
                for page_entry in pages:
                    p_num = int(page_entry["page"])
                    p_text = str(page_entry["text"])
                    if has_hidden_chars(p_text):
                        blocked_hidden.append(
                            {
                                "file": rel.as_posix(),
                                "reason": f"hidden Unicode chars on page {p_num}",
                            }
                        )
                        all_spans = []
                        break
                    combined_parts.append(p_text)
                    p_spans, _ = build_text_spans(
                        p_text,
                        source_file=rel.as_posix(),
                        digest=digest,
                        page=p_num,
                        max_spans=max(1, MAX_SPANS_PER_DOC - len(all_spans)),
                    )
                    all_spans.extend(p_spans)
                    if len(all_spans) >= MAX_SPANS_PER_DOC:
                        break
                if not all_spans:
                    continue
                full_text = "\n\n".join(combined_parts)
                seen_sha[digest] = source_id
                docs.append(
                    {
                        "source_id": source_id,
                        "title": fpath.stem,
                        "relative_path": rel.as_posix(),
                        "kind": "pdf",
                        "sha256": digest,
                        "char_count": len(full_text),
                        "dense_hint": True,
                        "spans": all_spans,
                    }
                )
                continue

            if b"\x00" in buf[:8000]:
                skipped.append({"file": rel.as_posix(), "reason": "binary_nul_bytes"})
                continue
            try:
                text = buf.decode("utf-8")
            except UnicodeDecodeError:
                skipped.append({"file": rel.as_posix(), "reason": "non_utf8"})
                continue

            if has_hidden_chars(text):
                blocked_hidden.append(
                    {
                        "file": rel.as_posix(),
                        "reason": "hidden Unicode control characters",
                    }
                )
                continue

            kind = TEXT_EXTENSIONS[ext]
            if zone == "research":
                meta_marker = detect_text_privacy_marker(text, kind)
                if meta_marker:
                    blocked_privacy.append(
                        {"file": rel.as_posix(), "reason": meta_marker}
                    )
                    continue

            spans, truncated = build_text_spans(
                text, source_file=rel.as_posix(), digest=digest
            )
            seen_sha[digest] = source_id
            docs.append(
                {
                    "source_id": source_id,
                    "title": fpath.stem,
                    "relative_path": rel.as_posix(),
                    "kind": kind,
                    "sha256": digest,
                    "char_count": len(text),
                    "spans_truncated": truncated,
                    "dense_hint": is_dense_document(text, kind),
                    "spans": spans,
                }
            )

    return docs, pending_ocr, skipped, duplicates, blocked_privacy, blocked_hidden


def cmd_preflight(args: argparse.Namespace) -> tuple[dict[str, object], int]:
    input_dir = Path(args.input).expanduser().resolve()
    out_dir = Path(args.out_dir).expanduser().resolve()
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    is_vault = (input_dir / "sources").is_dir() and any(
        (input_dir / "sources").glob("*.json")
    )
    skipped: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []
    if is_vault:
        docs, pending_ocr, blocked_privacy, blocked_hidden = (
            scan_existing_vault_sources(
                input_dir,
                zone=args.zone,
                topic_filter=args.topic,
            )
        )
    else:
        docs, pending_ocr, skipped, duplicates, blocked_privacy, blocked_hidden = (
            scan_raw_folder(
                input_dir,
                zone=args.zone,
                max_file_bytes=args.max_file_bytes,
            )
        )

    run_id = f"synth-{datetime.datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{sha256_hex(str(input_dir).encode())[:6]}"
    manifest = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "created_at": utc_now_iso(),
        "input_mode": "vault_sources" if is_vault else "folder",
        "zone": args.zone,
        "lens": args.lens,
        "wave_size": args.wave_size,
        "max_doc_chars": args.max_doc_chars,
        "counts": {
            "ready_docs": len(docs),
            "pending_ocr": len(pending_ocr),
            "skipped": len(skipped),
            "duplicates": len(duplicates),
            "blocked_privacy": len(blocked_privacy),
            "blocked_hidden_chars": len(blocked_hidden),
        },
        "blocked_privacy": blocked_privacy,
        "blocked_hidden_chars": blocked_hidden,
        "pending_ocr": pending_ocr,
        "skipped": skipped,
        "duplicates": duplicates,
        "docs": docs,
    }
    atomic_write_json(out_dir / "manifest.json", manifest)

    exit_code = 2 if (blocked_privacy or blocked_hidden) else 0
    return {
        "run_id": run_id,
        "status": "BLOCKED" if exit_code else "OK",
        "manifest_path": str(out_dir / "manifest.json"),
        "counts": manifest["counts"],
        "blocked_privacy": blocked_privacy,
        "blocked_hidden_chars": blocked_hidden,
    }, exit_code


def load_manifest(out_dir: Path) -> dict[str, object]:
    mpath = out_dir / "manifest.json"
    if not mpath.is_file():
        raise FileNotFoundError(
            f"manifest.json not found in {out_dir}. Run preflight first."
        )
    return json.loads(mpath.read_text(encoding="utf-8"))


def load_checkpoint(out_dir: Path) -> dict[str, dict[str, object]]:
    cpath = out_dir / "checkpoint.jsonl"
    records: dict[str, dict[str, object]] = {}
    if not cpath.is_file():
        return records
    for line in cpath.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if isinstance(item, dict) and item.get("source_id"):
            records[str(item["source_id"])] = item
    return records


def format_doc_packet(doc: dict[str, object], max_chars: int) -> dict[str, object]:
    parts: list[str] = []
    used = 0
    truncated = False
    for sp in doc.get("spans", []):
        if not isinstance(sp, dict):
            continue
        block = f"[{sp['span_id']}] (lines {sp.get('start_line', 1)}-{sp.get('end_line', 1)})\n{sp.get('text', '')}\n"
        if used + len(block) > max_chars:
            remaining = max(0, max_chars - used)
            if remaining > 80:
                parts.append(block[:remaining] + "\n...[truncated]\n")
            truncated = True
            break
        parts.append(block)
        used += len(block)
    return {
        "source_id": doc["source_id"],
        "title": doc["title"],
        "relative_path": doc["relative_path"],
        "kind": doc["kind"],
        "dense_hint": bool(doc.get("dense_hint")),
        "truncated": truncated,
        "span_ids": [
            sp["span_id"] for sp in doc.get("spans", []) if isinstance(sp, dict)
        ],
        "formatted_text": "\n".join(parts),
    }


def cmd_wave(args: argparse.Namespace) -> tuple[dict[str, object], int]:
    out_dir = Path(args.out_dir).expanduser().resolve()
    manifest = load_manifest(out_dir)
    if (
        manifest["counts"]["blocked_privacy"]
        or manifest["counts"]["blocked_hidden_chars"]
    ):
        raise PrivacyBlockError(
            "Manifest contains blocked privacy or hidden-character files; resolve before mapping."
        )
    done = load_checkpoint(out_dir)
    max_chars = int(
        args.max_doc_chars or manifest.get("max_doc_chars", DEFAULT_MAX_DOC_CHARS)
    )
    limit = int(args.limit or manifest.get("wave_size", DEFAULT_WAVE_SIZE))
    pending = [d for d in manifest.get("docs", []) if d["source_id"] not in done]
    selected = pending[:limit]
    packets = [format_doc_packet(doc, max_chars) for doc in selected]
    return {
        "run_id": manifest["run_id"],
        "lens": manifest["lens"],
        "total_ready": len(manifest.get("docs", [])),
        "already_done": len(done),
        "selected": len(packets),
        "remaining_after": max(0, len(pending) - len(packets)),
        "docs": packets,
    }, 0


def build_span_lookup(manifest: dict[str, object]) -> dict[str, set[str]]:
    lookup: dict[str, set[str]] = {}
    for doc in manifest.get("docs", []):
        sid = str(doc["source_id"])
        lookup[sid] = {
            str(sp["span_id"]) for sp in doc.get("spans", []) if isinstance(sp, dict)
        }
    return lookup


def cmd_record(args: argparse.Namespace) -> tuple[dict[str, object], int]:
    out_dir = Path(args.out_dir).expanduser().resolve()
    manifest = load_manifest(out_dir)
    span_lookup = build_span_lookup(manifest)
    raw = json.loads(Path(args.input).expanduser().read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else [raw]

    existing = load_checkpoint(out_dir)
    recorded = 0
    invalid_spans = 0
    unknown_sources = 0

    for item in items:
        if not isinstance(item, dict) or not item.get("source_id"):
            continue
        sid = str(item["source_id"])
        if sid not in span_lookup:
            unknown_sources += 1
            continue
        valid_set = span_lookup[sid]
        cleaned_claims = []
        flagged_claims = []
        for claim in item.get("claims", []):
            if not isinstance(claim, dict):
                continue
            sp_id = str(claim.get("span_id") or "")
            if sp_id in valid_set:
                cleaned_claims.append(claim)
            else:
                invalid_spans += 1
                flagged_claims.append({**claim, "validation_issue": "unknown_span_id"})
        record = {
            **item,
            "claims": cleaned_claims,
            "ungrounded_claims": flagged_claims,
            "recorded_at": utc_now_iso(),
        }
        existing[sid] = record
        recorded += 1

    lines = [json.dumps(existing[k], ensure_ascii=False) for k in sorted(existing)]
    atomic_write_text(
        out_dir / "checkpoint.jsonl", ("\n".join(lines) + "\n") if lines else ""
    )
    return {
        "recorded": recorded,
        "total_checkpointed": len(existing),
        "invalid_spans": invalid_spans,
        "unknown_sources": unknown_sources,
    }, 0


def _partition_citations(
    citations: object, span_lookup: dict[str, set[str]]
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    valid: list[dict[str, object]] = []
    invalid: list[dict[str, object]] = []
    seen_valid: set[tuple[str, str]] = set()
    for cite in citations if isinstance(citations, list) else []:
        if not isinstance(cite, dict):
            continue
        sid = str(cite.get("source_id") or "")
        sp_id = str(cite.get("span_id") or "")
        if sid in span_lookup and sp_id in span_lookup[sid]:
            key = (sid, sp_id)
            if key not in seen_valid:
                seen_valid.add(key)
                valid.append(cite)
        else:
            invalid.append({**cite, "reason": "source_or_span_not_in_manifest"})
    return valid, invalid


def cmd_verify(args: argparse.Namespace) -> tuple[dict[str, object], int]:
    out_dir = Path(args.out_dir).expanduser().resolve()
    manifest = load_manifest(out_dir)
    span_lookup = build_span_lookup(manifest)
    synth = json.loads(Path(args.synthesis).expanduser().read_text(encoding="utf-8"))

    verified_themes = []
    ungrounded_items = []
    verified_cite_count = 0
    ungrounded_cite_count = 0
    referenced_sources: set[str] = set()

    for theme in synth.get("themes", []):
        if not isinstance(theme, dict):
            continue
        good, bad = _partition_citations(theme.get("citations"), span_lookup)
        verified_cite_count += len(good)
        ungrounded_cite_count += len(bad)
        for c in good:
            referenced_sources.add(str(c["source_id"]))
        if good:
            verified_themes.append(
                {**theme, "citations": good, "dropped_citations": bad}
            )
        else:
            ungrounded_items.append(
                {"kind": "theme", "item": theme, "invalid_citations": bad}
            )

    verified_tensions = []
    for tension in synth.get("tensions", []):
        if not isinstance(tension, dict):
            continue
        good, bad = _partition_citations(tension.get("citations"), span_lookup)
        verified_cite_count += len(good)
        ungrounded_cite_count += len(bad)
        for c in good:
            referenced_sources.add(str(c["source_id"]))
        if good:
            verified_tensions.append(
                {**tension, "citations": good, "dropped_citations": bad}
            )
        else:
            ungrounded_items.append(
                {"kind": "tension", "item": tension, "invalid_citations": bad}
            )

    verified_payload = {
        "schema_version": "1.0.0",
        "run_id": manifest["run_id"],
        "lens": manifest["lens"],
        "trust_status": "not checked",
        "source_kind": "ai_synthesis",
        "verified_at": utc_now_iso(),
        "title": str(synth.get("title") or f"Synthesis ({manifest['lens']})"),
        "executive_summary": str(synth.get("executive_summary") or ""),
        "derived_from": sorted(referenced_sources),
        "themes": verified_themes,
        "tensions": verified_tensions,
        "open_questions": [
            str(q) for q in synth.get("open_questions", []) if str(q).strip()
        ],
        "connectors": [c for c in synth.get("connectors", []) if isinstance(c, dict)],
        "ungrounded": ungrounded_items,
        "stats": {
            "ready_docs": manifest["counts"]["ready_docs"],
            "referenced_sources": len(referenced_sources),
            "verified_themes": len(verified_themes),
            "verified_tensions": len(verified_tensions),
            "verified_citations": verified_cite_count,
            "ungrounded_citations": ungrounded_cite_count,
            "ungrounded_items": len(ungrounded_items),
            "pending_ocr_count": manifest["counts"]["pending_ocr"],
        },
    }
    atomic_write_json(out_dir / "verified-synthesis.json", verified_payload)
    return {
        "verified_path": str(out_dir / "verified-synthesis.json"),
        "stats": verified_payload["stats"],
    }, 0


def cmd_render(args: argparse.Namespace) -> tuple[dict[str, object], int]:
    out_dir = Path(args.out_dir).expanduser().resolve()
    manifest = load_manifest(out_dir)
    verified_path = out_dir / "verified-synthesis.json"
    if not verified_path.is_file():
        raise FileNotFoundError(
            f"verified-synthesis.json not found in {out_dir}. Run verify first."
        )
    verified = json.loads(verified_path.read_text(encoding="utf-8"))
    topic = args.topic

    derived_from = verified.get("derived_from", [])
    doc_titles = {d["source_id"]: d["title"] for d in manifest.get("docs", [])}

    md_lines = [
        "---",
        "source_kind: ai_synthesis",
        "trust_status: not checked",
        f"run_id: {verified['run_id']}",
        f"lens: {verified['lens']}",
        f"topic: {topic}",
        f"generated_at: {verified['verified_at']}",
        "derived_from:",
    ]
    if derived_from:
        for sid in derived_from:
            md_lines.append(f"  - {sid}")
    else:
        md_lines.append("  - none")
    md_lines.extend(
        [
            "---",
            "",
            f"# {verified['title']}",
            "",
            "> Low-trust AI synthesis source (`trust_status: not checked`). Stays at low trust",
            "> until a person reviews, references, or confirms specific findings into ongoing work.",
            "",
            "## Executive summary",
            "",
            verified.get("executive_summary") or "(No summary provided.)",
            "",
            "## Verified themes",
            "",
        ]
    )

    if not verified.get("themes"):
        md_lines.append("- No citation-verified themes were produced.")
        md_lines.append("")
    for theme in verified.get("themes", []):
        conf = theme.get("confidence", "medium")
        cites = ", ".join(
            f"`{c['source_id']}#{c['span_id']}`" for c in theme.get("citations", [])
        )
        md_lines.append(f"### {theme.get('name', 'Theme')} (confidence: {conf})")
        md_lines.append("")
        md_lines.append(str(theme.get("summary") or ""))
        md_lines.append("")
        md_lines.append(f"- **Citations:** {cites}")
        md_lines.append("")

    if verified.get("tensions"):
        md_lines.extend(["## Tensions and both sides", ""])
        for tension in verified["tensions"]:
            cites = ", ".join(
                f"`{c['source_id']}#{c['span_id']}`"
                for c in tension.get("citations", [])
            )
            md_lines.append(f"### {tension.get('topic', 'Tension')}")
            md_lines.append("")
            md_lines.append(f"- **Case for:** {tension.get('case_for', '')}")
            md_lines.append(f"- **Case against:** {tension.get('case_against', '')}")
            md_lines.append(f"- **Citations:** {cites}")
            md_lines.append("")

    if verified.get("open_questions"):
        md_lines.extend(["## Open questions", ""])
        for q in verified["open_questions"]:
            md_lines.append(f"- {q}")
        md_lines.append("")

    if verified.get("ungrounded"):
        md_lines.extend(["## Ungrounded claims (needs human check)", ""])
        for entry in verified["ungrounded"]:
            label = (
                entry.get("item", {}).get("name")
                or entry.get("item", {}).get("topic")
                or "Item"
            )
            md_lines.append(
                f"- **{label}:** dropped because no cited span matched manifest."
            )
        md_lines.append("")

    md_lines.extend(["## Coverage and gaps", ""])
    stats = verified["stats"]
    md_lines.append(
        f"- **Documents ready:** {stats['ready_docs']} | **Referenced in synthesis:** {stats['referenced_sources']}"
    )
    md_lines.append(
        f"- **Verified citations:** {stats['verified_citations']} | **Ungrounded citations flagged:** {stats['ungrounded_citations']}"
    )
    if manifest.get("pending_ocr"):
        md_lines.append("")
        md_lines.append("### Files pending OCR or extraction")
        md_lines.append("")
        for item in manifest["pending_ocr"]:
            md_lines.append(f"- `{item.get('file')}` ({item.get('reason')})")
    if manifest.get("skipped"):
        md_lines.append("")
        md_lines.append("### Skipped files")
        md_lines.append("")
        for item in manifest["skipped"]:
            md_lines.append(f"- `{item.get('file')}` ({item.get('reason')})")
    if derived_from:
        md_lines.append("")
        md_lines.append("### Derived from sources")
        md_lines.append("")
        for sid in derived_from:
            md_lines.append(f"- `{sid}` — {doc_titles.get(sid, sid)}")
    md_lines.append("")

    preview_path = out_dir / "synthesis-preview.md"
    preview_text = "\n".join(md_lines)
    atomic_write_text(preview_path, preview_text)

    # Proposal bundle: default landing is one low-trust source; optional apply expands notes/links.
    notes = []
    cites = []
    theme_id_by_name: dict[str, str] = {}
    for idx, theme in enumerate(verified.get("themes", []), start=1):
        note_id = f"it-{verified['run_id']}-t{idx}"
        name = str(theme.get("name") or f"Theme {idx}")
        theme_id_by_name[name] = note_id
        notes.append(
            {
                "id": note_id,
                "topic": topic,
                "name": name,
                "note": str(theme.get("summary") or ""),
                "trust_status": "not checked",
                "properties": {
                    "confidence": theme.get("confidence", "medium"),
                    "run_id": verified["run_id"],
                    "lens": verified["lens"],
                },
            }
        )
        for c in theme.get("citations", []):
            cites.append(
                {
                    "referenceId": c["source_id"],
                    "targetCollection": "items",
                    "targetId": note_id,
                    "spanId": c["span_id"],
                    "quote": str(c.get("quote") or "")[:300],
                    "why": f"Supports theme '{name}'",
                    "trust_status": "not checked",
                }
            )

    connectors = []
    for idx, conn in enumerate(verified.get("connectors", []), start=1):
        from_id = theme_id_by_name.get(str(conn.get("from_theme") or ""))
        to_id = theme_id_by_name.get(str(conn.get("to_theme") or ""))
        if not from_id or not to_id or from_id == to_id:
            continue
        connectors.append(
            {
                "id": f"rel-{verified['run_id']}-c{idx}",
                "topic": topic,
                "from": from_id,
                "to": to_id,
                "label": str(conn.get("label") or "relates to"),
                "why": str(conn.get("why") or ""),
                "trust_status": "not checked",
            }
        )

    bundle = {
        "schema_version": "1.0.0",
        "run_id": verified["run_id"],
        "topic": topic,
        "landing_mode": "low_trust_source_first",
        "synthesis_source": {
            "topic": topic,
            "title": verified["title"],
            "filename": f"{verified['run_id']}-synthesis.md",
            "refType": "ai_synthesis",
            "trust_status": "not checked",
            "tags": ["ai-synthesis", "low-trust", verified["lens"], verified["run_id"]],
            "derived_from": derived_from,
            "body_file": str(preview_path),
        },
        "optional_graph_expansion": {
            "apply_note": "Only import these cards when the user explicitly requests graph expansion; every record stays trust_status='not checked'.",
            "notes": notes,
            "connectors": connectors,
            "cites": cites,
        },
    }
    bundle_path = out_dir / "proposal-bundle.json"
    atomic_write_json(bundle_path, bundle)

    return {
        "preview_path": str(preview_path),
        "bundle_path": str(bundle_path),
        "notes_available": len(notes),
        "connectors_available": len(connectors),
        "cites_available": len(cites),
    }, 0


def print_script_report(
    status: str, exit_code: int, summary: str, next_steps: list[str]
) -> None:
    print("\n=== SCRIPT REPORT ===")
    print(f"Status: {status} (exit {exit_code})")
    print(f"Summary: {summary}")
    print("Consider next:")
    for step in next_steps:
        print(f"- {step}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic preflight, checkpointing, citation verification, and rendering for document-synthesis."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pre = sub.add_parser(
        "preflight",
        help="Scan folder or vault sources, enforce privacy gate, build manifest.",
    )
    p_pre.add_argument(
        "--input", required=True, help="Input document folder or vault zone directory."
    )
    p_pre.add_argument(
        "--out-dir", required=True, help="Output working directory for run artifacts."
    )
    p_pre.add_argument(
        "--zone", choices=["research", "local-private"], default="research"
    )
    p_pre.add_argument("--lens", default="digest", help="Synthesis lens name.")
    p_pre.add_argument(
        "--topic",
        default=None,
        help="Optional topic filter when reading a vault sources/ directory.",
    )
    p_pre.add_argument("--wave-size", type=int, default=DEFAULT_WAVE_SIZE)
    p_pre.add_argument("--max-doc-chars", type=int, default=DEFAULT_MAX_DOC_CHARS)
    p_pre.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    p_pre.add_argument("--json", action="store_true")
    p_pre.add_argument("--quiet", action="store_true")

    p_wave = sub.add_parser("wave", help="Return next N unprocessed document packets.")
    p_wave.add_argument("--out-dir", required=True)
    p_wave.add_argument("--limit", type=int, default=None)
    p_wave.add_argument("--max-doc-chars", type=int, default=None)
    p_wave.add_argument("--json", action="store_true")
    p_wave.add_argument("--quiet", action="store_true")

    p_rec = sub.add_parser(
        "record", help="Validate and append wave map extractions to checkpoint.jsonl."
    )
    p_rec.add_argument("--out-dir", required=True)
    p_rec.add_argument(
        "--input",
        required=True,
        help="Path to JSON file containing mapped document extraction(s).",
    )
    p_rec.add_argument("--json", action="store_true")
    p_rec.add_argument("--quiet", action="store_true")

    p_ver = sub.add_parser(
        "verify", help="Verify synthesis citations against manifest.json."
    )
    p_ver.add_argument("--out-dir", required=True)
    p_ver.add_argument(
        "--synthesis", required=True, help="Path to reduce synthesis JSON."
    )
    p_ver.add_argument("--json", action="store_true")
    p_ver.add_argument("--quiet", action="store_true")

    p_ren = sub.add_parser(
        "render",
        help="Render low-trust synthesis source Markdown and proposal bundle JSON.",
    )
    p_ren.add_argument("--out-dir", required=True)
    p_ren.add_argument("--topic", default="workspace-main")
    p_ren.add_argument("--json", action="store_true")
    p_ren.add_argument("--quiet", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "preflight": cmd_preflight,
        "wave": cmd_wave,
        "record": cmd_record,
        "verify": cmd_verify,
        "render": cmd_render,
    }
    try:
        result, code = handlers[args.command](args)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return code
        if args.quiet:
            return code
        status = "FAIL" if code else "OK"
        summary = json.dumps(result, ensure_ascii=False)
        if args.command == "preflight":
            c = result["counts"]
            summary = (
                f"ready={c['ready_docs']}, pending_ocr={c['pending_ocr']}, "
                f"skipped={c['skipped']}, duplicates={c['duplicates']}, "
                f"blocked_privacy={c['blocked_privacy']}, blocked_hidden={c['blocked_hidden_chars']}"
            )
            next_steps = (
                [
                    "Stop and review blocked privacy or hidden-character files before any AI call."
                ]
                if code
                else [
                    "Run wave mapping on ready documents and track any pending_ocr gaps."
                ]
            )
        elif args.command == "wave":
            summary = f"selected={result['selected']}, done={result['already_done']}/{result['total_ready']}, remaining={result['remaining_after']}"
            next_steps = (
                ["Run the reduce synthesis stage on checkpoint.jsonl."]
                if result["selected"] == 0
                else ["Map the selected wave packets and commit results with record."]
            )
        elif args.command == "record":
            summary = f"recorded={result['recorded']}, total={result['total_checkpointed']}, invalid_spans={result['invalid_spans']}"
            next_steps = [
                "Request the next wave or proceed to reduce once remaining is 0."
            ]
        elif args.command == "verify":
            st = result["stats"]
            summary = (
                f"themes={st['verified_themes']}, tensions={st['verified_tensions']}, "
                f"verified_cites={st['verified_citations']}, ungrounded_cites={st['ungrounded_citations']}"
            )
            next_steps = [
                "Run render to generate the low-trust synthesis-preview.md source and proposal bundle."
            ]
        else:
            summary = (
                f"preview={result['preview_path']}, notes={result['notes_available']}, "
                f"connectors={result['connectors_available']}, cites={result['cites_available']}"
            )
            next_steps = [
                "Land synthesis-preview.md as a low-trust source (trust_status='not checked').",
                "Optionally expand proposal-bundle.json into graph notes only if the user asks.",
            ]
        print_script_report(status, code, summary, next_steps)
        return code
    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(json.dumps({"status": "FAIL", "error": str(exc)}), file=sys.stderr)
        elif not args.quiet:
            print_script_report(
                "FAIL",
                1,
                f"{args.command} failed: {exc}",
                ["Inspect the error above and fix inputs before retrying."],
            )
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
