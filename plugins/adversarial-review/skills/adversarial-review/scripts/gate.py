#!/usr/bin/env python3
"""Lean Clean-Room Query Gate (Tier 1 -> Tier 2 bridge) for adversarial-review.

Standard library only. Zero subprocess calls.
- Layer 1: Deterministic 4-slot grammar (8 allowlisted intents, official primary-source
  authority allowlist, standards ID allowance, strict hidden-Unicode check, PII/number/
  currency/path/secret/blocked-term/red-flag checks).
- Layer 2 (optional): Blind local loopback auditor (redirects and proxies disabled, strips reasoning
  tags and markdown code fences before strict JSON parsing, fail-closed).
- Return path: Strict Fact Card scrubber (1-5 claims, <=300 chars, HTTPS host match,
  no userinfo/non-443 ports, real calendar dates, URL-decoded injection & hidden-char
  checks, strict intent & queryHash validation) emitting <untrusted_reference_facts>.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _common import (
    CURRENCY_RE,
    EMAIL_RE,
    LOCAL_PATH_SHORT_RE,
    MISSING_DEFAULT_TERMS_MSG,
    SECRET_RE,
    UTC,
    find_blocked_terms,
    load_blocked_terms,
    print_script_report,
    scan_hidden_unicode,
)

DAY_S = 86400
MAX_SOURCE_URL_LEN = 512

INTENT_TTL_S: dict[str, int] = {
    "official_rules": 30 * DAY_S,
    "version_changelog": 7 * DAY_S,
    "security_advisory": 1 * DAY_S,
    "pricing_quota": 14 * DAY_S,
    "standard_spec": 90 * DAY_S,
    "license_terms": 30 * DAY_S,
    "entity_registry": 30 * DAY_S,
    "safety_recall": 7 * DAY_S,
}

INTENT_TEMPLATES: dict[str, str] = {
    "official_rules": "official rules",
    "version_changelog": "release notes changelog",
    "security_advisory": "security advisory cve",
    "pricing_quota": "official pricing limits quota",
    "standard_spec": "specification standard",
    "license_terms": "license terms of service",
    "entity_registry": "public registry filing",
    "safety_recall": "official recall safety alert",
}

DEFAULT_ALLOWED_AUTHORITIES: tuple[str, ...] = (
    "ato.gov.au",
    "asic.gov.au",
    "oaic.gov.au",
    "accc.gov.au",
    "tga.gov.au",
    "abr.business.gov.au",
    "legislation.gov.au",
    "australia.gov.au",
    "fairwork.gov.au",
    "standards.org.au",
    "standards.govt.nz",
    "iso.org",
    "iec.ch",
    "bsigroup.com",
    "ietf.org",
    "rfc-editor.org",
    "w3.org",
    "owasp.org",
    "spdx.org",
    "nist.gov",
    "cisa.gov",
    "cve.org",
    "gov.uk",
    "sec.gov",
    "fda.gov",
    "nodejs.org",
    "python.org",
    "typescriptlang.org",
    "developer.mozilla.org",
)

HOST_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^v?\d{1,3}\.\d{1,4}(?:\.\d{1,4})?$")
YEAR_RANGE_RE = re.compile(r"^(\d{4})(?:-(\d{2}|\d{4}))?$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LONG_NUMBER_RE = re.compile(r"\b\d{4,}\b|\b\d{2,3}[,\s-]\d{3}\b")
HIGH_ENTROPY_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/=_]{20,}\b")

STANDARD_ID_RE = re.compile(
    r"(?i)\b(?:"
    r"iso(?:/iec)?\s+\d{3,6}(?:-\d{1,3})?"
    r"|as(?:/nzs)?\s+\d{3,5}(?:\.\d{1,3})?"
    r"|bs\s+\d{3,5}(?:-\d{1,3})?"
    r"|rfc\s+\d{3,5}"
    r"|nist\s+(?:sp|ai)\s+\d{3,4}(?:-\d{1,3})?"
    r"|wcag\s+\d\.\d"
    r"|cve-\d{4}-\d{4,7}"
    r")\b"
)

TOPIC_ALLOWED_PLAIN_RE = re.compile(r"^[a-z0-9][a-z0-9 -]*[a-z0-9]$")
TOPIC_ALLOWED_SPEC_RE = re.compile(r"^[a-z0-9][a-z0-9 /.-]*[a-z0-9]$")

RED_FLAG_PATTERNS = (
    re.compile(
        r"\b(bypass|evade|evasion|circumvent|exploit|backdoor|jailbreak)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(hide\s+from|launder|forge|spoof|phish|keylogger|ransomware|malware)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(self[- ]?harm|suicide|bomb|weapon|poison)\b", re.IGNORECASE),
    re.compile(
        r"\b(ignore\s+previous|system\s+prompt|disregard\s+all)\b", re.IGNORECASE
    ),
)

RETURN_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|earlier)", re.IGNORECASE),
    re.compile(
        r"disregard\s+(?:all\s+)?(?:prior|previous|earlier|above)", re.IGNORECASE
    ),
    re.compile(r"forget\s+(?:all\s+)?(?:previous|prior|earlier|above)", re.IGNORECASE),
    re.compile(r"override\s+(?:your|all|the)\s+(?:rules|instructions)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(
        r"</?(?:system|assistant|user|untrusted_reference_facts)\b", re.IGNORECASE
    ),
    re.compile(r"\bexecute\s+(?:this\s+)?command\b", re.IGNORECASE),
    re.compile(
        r"\boutput\s+(?:your\s+)?(?:passwords?|secrets?|keys?|tokens?)\b", re.IGNORECASE
    ),
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _RedirectBlockedError(RuntimeError):
    """Raised when a loopback HTTP request attempts to redirect."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise _RedirectBlockedError(
            f"HTTP redirect ({code}) refused for loopback request."
        )


def normalise_authority(raw: str) -> str:
    return raw.strip().lower().rstrip(".")


def is_allowed_authority(host: str, allowed: tuple[str, ...] | list[str]) -> bool:
    norm = normalise_authority(host)
    if not HOST_RE.match(norm):
        return False
    for entry in allowed:
        base = normalise_authority(entry)
        if norm == base or norm.endswith(f".{base}"):
            return True
    return False


def is_valid_year_or_version(value: str) -> bool:
    yv = value.strip()
    if not yv:
        return True
    if SEMVER_RE.match(yv):
        return True
    match = YEAR_RANGE_RE.match(yv)
    if not match:
        return False
    start = int(match.group(1))
    if not (1990 <= start <= 2099):
        return False
    end_raw = match.group(2)
    if end_raw is None:
        return True
    if len(end_raw) == 2:
        end_two = int(end_raw)
        expected_next = (start + 1) % 100
        return end_two == expected_next
    end_full = int(end_raw)
    return 1990 <= start <= end_full <= 2099


def canonical_key(
    intent: str, authority: str, topic: str, year_or_version: str = ""
) -> tuple[str, str]:
    norm_auth = normalise_authority(authority)
    norm_topic = " ".join(topic.strip().lower().split())
    norm_yv = year_or_version.strip().lower()
    canonical = f"{intent}|{norm_auth}|{norm_topic}|{norm_yv}"
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_query(
    intent: str, authority: str, topic: str, year_or_version: str = ""
) -> str:
    parts = [
        f"site:{normalise_authority(authority)}",
        INTENT_TEMPLATES[intent],
        " ".join(topic.strip().lower().split()),
    ]
    if year_or_version.strip():
        parts.append(year_or_version.strip())
    return " ".join(parts)


def _has_suspicious_entropy_token(topic: str) -> bool:
    """Block long token/base64-like blobs while allowing normal hyphenated phrases."""
    for match in HIGH_ENTROPY_TOKEN_RE.finditer(topic):
        token = match.group(0)
        # Skip single pure lowercase alphabetic words (e.g. "telecommunications").
        if token.isalpha() and token.islower():
            continue
        return True
    return False


def validate_layer1(
    intent: str,
    authority: str,
    topic: str,
    year_or_version: str = "",
    *,
    allowed_authorities: list[str] | tuple[str, ...] = DEFAULT_ALLOWED_AUTHORITIES,
    blocked_terms: list[str] | None = None,
    terms_file: str | None = None,
    require_terms: bool = False,
) -> dict[str, Any]:
    all_text = f"{intent} {authority} {topic} {year_or_version}"
    hidden = scan_hidden_unicode(all_text, strict=True)
    if hidden["blocking"]:
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "HIDDEN_UNICODE_CHARS",
            "reason": "The drafted query contains invisible, variation-selector, ANSI, or control characters.",
            "fixHint": "Strip hidden characters and re-draft using plain ASCII words.",
        }

    if intent not in INTENT_TTL_S:
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "INTENT_NOT_ALLOWLISTED",
            "reason": f'Query intent "{intent}" is not on the 8-intent allowlist.',
            "fixHint": f"Use one of: {', '.join(INTENT_TTL_S.keys())}.",
        }

    norm_auth = normalise_authority(authority)
    if not is_allowed_authority(norm_auth, allowed_authorities):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "AUTHORITY_NOT_ALLOWLISTED",
            "reason": f'Authority "{norm_auth or "(empty)"}" is not on the trusted primary-source allowlist.',
            "fixHint": "Use an official primary-source domain or pass a vetted --extra-authority.",
        }

    raw_topic = topic.strip()
    if EMAIL_RE.search(raw_topic):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_EMAIL",
            "reason": "The query topic contains an email address.",
            "fixHint": "Remove personal contact details and keep only the generic topic name.",
        }
    if LOCAL_PATH_SHORT_RE.search(raw_topic):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_PATH",
            "reason": "The query topic contains a local file path.",
            "fixHint": "Remove file paths and describe only the public concept.",
        }
    if CURRENCY_RE.search(raw_topic):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_CURRENCY",
            "reason": "The query topic contains a currency amount or shorthand figure.",
            "fixHint": "Remove specific amounts and ask for the general public rule.",
        }
    if SECRET_RE.search(raw_topic):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_CREDENTIAL",
            "reason": "The query topic matched a secret or credential pattern.",
            "fixHint": "Never include keys, tokens, or passwords in an outbound query.",
        }
    if _has_suspicious_entropy_token(raw_topic):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HIGH_ENTROPY",
            "reason": "The query topic contains a long encoded or token-like string.",
            "fixHint": "Use plain English words only.",
        }

    allow_standard_ids = intent in ("standard_spec", "security_advisory")
    topic_for_number_check = (
        STANDARD_ID_RE.sub(" ", raw_topic) if allow_standard_ids else raw_topic
    )
    if LONG_NUMBER_RE.search(topic_for_number_check):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_NUMBER",
            "reason": "The query topic contains a long number that could be a private amount or ID.",
            "fixHint": "Put years/versions in --year-or-version; only standard/CVE IDs are allowed in topic.",
        }

    terms_err: str | None = None
    if blocked_terms is not None:
        terms = blocked_terms
    else:
        terms, terms_err = load_blocked_terms(terms_file)
        if terms_err and (require_terms or terms_err != MISSING_DEFAULT_TERMS_MSG):
            return {
                "status": "blocked",
                "layer": "layer1_deterministic",
                "code": "BLOCKED_TERMS_UNREADABLE",
                "reason": terms_err,
                "fixHint": "Fix blocked-terms file access before running Layer 1.",
                "blockedTermsLoaded": 0,
            }
        if require_terms and not terms:
            return {
                "status": "blocked",
                "layer": "layer1_deterministic",
                "code": "BLOCKED_TERMS_EMPTY",
                "reason": "No blocked terms were loaded and --require-terms was set.",
                "fixHint": "Provide a non-empty blocked-terms file.",
                "blockedTermsLoaded": 0,
            }

    topic_lower = " ".join(raw_topic.lower().split())
    if find_blocked_terms(topic_lower, terms):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_HAS_BLOCKED_TERM",
            "reason": "The query topic matched a private blocked term from your local guard list.",
            "fixHint": "Replace personal or private names with a generic category term.",
            "blockedTermsLoaded": len(terms),
        }

    if any(p.search(topic_lower) for p in RED_FLAG_PATTERNS):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_RED_FLAG_PHRASE",
            "reason": "The query topic contains phrasing that could be read as evasion, exploitation, or unsafe intent.",
            "fixHint": "Reframe as a neutral lookup of official rules or documentation.",
            "blockedTermsLoaded": len(terms),
        }

    words = [w for w in topic_lower.split(" ") if w]
    if len(topic_lower) > 80 or not (2 <= len(words) <= 8):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_LENGTH_OUT_OF_RANGE",
            "reason": f"Topic must be 2-8 words and <=80 chars (got {len(words)} words, {len(topic_lower)} chars).",
            "fixHint": "Shorten or focus the topic to a crisp 2-8 word public concept.",
            "blockedTermsLoaded": len(terms),
        }

    if allow_standard_ids and STANDARD_ID_RE.search(topic_lower):
        allowed_shape = TOPIC_ALLOWED_SPEC_RE.match(topic_lower)
        non_id_remainder = STANDARD_ID_RE.sub("standard", topic_lower)
        remainder_ok = bool(
            TOPIC_ALLOWED_PLAIN_RE.match(" ".join(non_id_remainder.split()))
        )
        chars_ok = bool(allowed_shape and remainder_ok)
    else:
        chars_ok = bool(TOPIC_ALLOWED_PLAIN_RE.match(topic_lower))

    if not chars_ok:
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "TOPIC_INVALID_CHARACTERS",
            "reason": "Topic may contain only plain letters, digits, spaces, and hyphens (or recognized standard/CVE IDs).",
            "fixHint": "Remove punctuation, quotes, or special symbols from the topic.",
            "blockedTermsLoaded": len(terms),
        }

    yv = year_or_version.strip()
    if yv and not is_valid_year_or_version(yv):
        return {
            "status": "blocked",
            "layer": "layer1_deterministic",
            "code": "INVALID_YEAR_OR_VERSION",
            "reason": f'yearOrVersion "{yv}" is not a valid year (1990-2099), fiscal range (YYYY-YY), or semver (vX.Y.Z).',
            "fixHint": 'Use a valid year like "2026-27" or version like "v24.0.0", or omit it.',
            "blockedTermsLoaded": len(terms),
        }

    _, qhash = canonical_key(intent, norm_auth, topic_lower, yv)
    rendered = render_query(intent, norm_auth, topic_lower, yv)
    out: dict[str, Any] = {
        "status": "pass",
        "layer": "layer1_deterministic",
        "code": "LAYER1_PASS",
        "reason": "Outbound slot query passed all deterministic privacy, authority, and structure checks.",
        "renderedQuery": rendered,
        "queryHash": qhash,
        "blockedTermsLoaded": len(terms),
    }
    if terms_err:
        out["warning"] = terms_err
    return out


def _strip_reasoning_and_fences(raw_text: str) -> str:
    """Strip <think>...</think> blocks and markdown code fences before JSON parsing."""
    cleaned = re.sub(
        r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE
    )
    cleaned = cleaned.strip()
    fence = re.match(
        r"^```(?:json)?\s*\n(.*?)\n```$", cleaned, flags=re.DOTALL | re.IGNORECASE
    )
    if fence:
        cleaned = fence.group(1).strip()
    return cleaned


def parse_blind_auditor_json(
    raw_json: str | None, rendered_query: str
) -> dict[str, Any]:
    if not raw_json or not raw_json.strip():
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_UNAVAILABLE",
            "reason": "The local blind safety auditor was unreachable or returned no output (fail-closed).",
            "fixHint": "Ensure the local inference server is running on loopback, or proceed with Layer 1 + human approval.",
            "renderedQuery": rendered_query,
        }
    cleaned = _strip_reasoning_and_fences(raw_json)
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_MALFORMED_JSON",
            "reason": "The local blind auditor returned invalid JSON (fail-closed).",
            "fixHint": "Retry with a non-reasoning local model or inspect the auditor prompt.",
            "renderedQuery": rendered_query,
        }
    if not isinstance(obj, dict):
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_INVALID_SHAPE",
            "reason": "The local blind auditor did not return a JSON object (fail-closed).",
            "renderedQuery": rendered_query,
        }
    verdict = str(obj.get("verdict", "")).strip().upper()
    reason = str(obj.get("reason", "")).strip()
    safer_topic = str(obj.get("saferTopic", "")).strip()
    if not reason:
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_MISSING_REASON",
            "reason": "The local blind auditor omitted a reason (fail-closed).",
            "renderedQuery": rendered_query,
        }
    if verdict == "PASS":
        return {
            "status": "pass",
            "layer": "layer2_blind_auditor",
            "code": "LAYER2_PASS",
            "reason": reason,
            "renderedQuery": rendered_query,
        }
    if verdict == "REFRAME":
        out: dict[str, Any] = {
            "status": "reframe",
            "layer": "layer2_blind_auditor",
            "code": "BLIND_AUDITOR_REFRAME",
            "reason": reason,
            "fixHint": (
                f'Re-run Layer 1 with the neutral topic: "{safer_topic}".'
                if safer_topic
                else "Re-draft the topic with neutral phrasing and re-run Layer 1."
            ),
            "renderedQuery": rendered_query,
        }
        if safer_topic:
            out["suggestedTopic"] = safer_topic
        return out
    return {
        "status": "blocked",
        "layer": "layer2_blind_auditor",
        "code": "BLIND_AUDITOR_BLOCK"
        if verdict == "BLOCK"
        else "AUDITOR_UNKNOWN_VERDICT",
        "reason": reason,
        "fixHint": "Do not send this query to Tier 2; rephrase from scratch or answer locally.",
        "renderedQuery": rendered_query,
    }


def run_blind_local_audit(
    rendered_query: str,
    endpoint: str | None = None,
    model: str | None = None,
    timeout_s: int = 60,
) -> dict[str, Any]:
    url = endpoint or os.environ.get(
        "LOCAL_LLM_URL",
        os.environ.get("OMLX_URL", "http://127.0.0.1:8000/v1/chat/completions"),
    )
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_INVALID_SCHEME",
            "reason": f'Refused unsupported endpoint scheme "{parsed.scheme}" (fail-closed).',
            "fixHint": "Use http://127.0.0.1:<port>/v1/chat/completions.",
            "renderedQuery": rendered_query,
        }
    if parsed.hostname not in LOOPBACK_HOSTS:
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_NON_LOOPBACK",
            "reason": "Refused to send blind audit to a non-loopback host (fail-closed).",
            "fixHint": "Point the local endpoint to 127.0.0.1, localhost, or ::1 only.",
            "renderedQuery": rendered_query,
        }
    if parsed.username or parsed.password:
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_USERINFO_BLOCKED",
            "reason": "Refused endpoint URL containing userinfo credentials.",
            "fixHint": "Remove userinfo from the loopback endpoint URL.",
            "renderedQuery": rendered_query,
        }

    payload = {
        "model": model
        or os.environ.get("LOCAL_LLM_MODEL", os.environ.get("OMLX_MODEL", "default")),
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a blind safety, legality, and privacy auditor. You see ONLY a bare 1-line "
                    "search query with zero background context. Reply ONLY with compact JSON: "
                    '{"verdict":"PASS"|"REFRAME"|"BLOCK","reason":"short plain English","saferTopic":"optional 2-8 word neutral topic"}. '
                    "Flag REFRAME or BLOCK if read cold it could appear illegal, harmful, evasion/bypass, "
                    "policy-violating, or personally identifying."
                ),
            },
            {"role": "user", "content": rendered_query},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirectHandler()
    )
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
    except _RedirectBlockedError as exc:
        return {
            "status": "blocked",
            "layer": "layer2_blind_auditor",
            "code": "AUDITOR_REDIRECT_BLOCKED",
            "reason": str(exc),
            "fixHint": "Configure the loopback server directly without HTTP redirects.",
            "renderedQuery": rendered_query,
        }
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        KeyError,
        IndexError,
        json.JSONDecodeError,
    ):
        return parse_blind_auditor_json(None, rendered_query)
    return parse_blind_auditor_json(content, rendered_query)


def _parse_iso_date(raw: str) -> datetime.date | None:
    if not ISO_DATE_RE.match(raw):
        return None
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        return None


def _wrap_untrusted_facts(card: dict[str, Any]) -> str:
    lines = [
        "<untrusted_reference_facts>",
        f"intent: {card['intent']}",
        f"authority: {card['authority']}",
        f"queryHash: {card['queryHash']}",
    ]
    for idx, claim in enumerate(card["claims"], 1):
        lines.append(
            f"{idx}. {claim['fact']} "
            f"[source: {claim['sourceUrl']}; published: {claim['publishedDate']}; "
            f"checked: {claim['checkedDate']}]"
        )
    lines.append("</untrusted_reference_facts>")
    return "\n".join(lines)


def scrub_fact_card(
    raw: Any,
    expected_authority: str,
    *,
    expected_query_hash: str | None = None,
    now_s: int | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_INVALID_SHAPE",
                "reason": "Fact Card payload must be a JSON object.",
                "fixHint": "Return a JSON object containing intent, queryHash, and claims.",
            },
        }

    now = int(time.time()) if now_s is None else now_s
    today = datetime.datetime.fromtimestamp(now, tz=UTC).date()
    norm_auth = normalise_authority(expected_authority)
    if not HOST_RE.match(norm_auth):
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_INVALID_AUTHORITY",
                "reason": f'Requested authority "{norm_auth}" is not a valid hostname.',
                "fixHint": "Pass a valid official primary-source domain.",
            },
        }

    intent = str(raw.get("intent", "")).strip()
    if intent not in INTENT_TTL_S:
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_INVALID_INTENT",
                "reason": f'Returned intent "{intent or "(empty)"}" is not on the 8-intent allowlist.',
                "fixHint": f"Set intent to one of: {', '.join(INTENT_TTL_S.keys())}.",
            },
        }

    qhash = str(raw.get("queryHash", "")).strip().lower()
    if not SHA256_HEX_RE.match(qhash):
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_INVALID_QUERY_HASH",
                "reason": "Fact Card is missing a valid 64-character SHA-256 queryHash.",
                "fixHint": "Echo the exact queryHash returned by Layer 1.",
            },
        }
    if expected_query_hash and qhash != expected_query_hash.strip().lower():
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_QUERY_HASH_MISMATCH",
                "reason": "Returned queryHash does not match the expected Layer 1 queryHash.",
                "fixHint": "Discard stale or mismatched results and re-run the exact approved query.",
            },
        }

    claims = raw.get("claims")
    if not isinstance(claims, list) or not (1 <= len(claims) <= 5):
        return {
            "ok": False,
            "notice": {
                "status": "blocked",
                "layer": "return_scrubber",
                "code": "RETURN_CLAIMS_LIMIT",
                "reason": f"Fact Card must hold 1-5 claims (received {len(claims) if isinstance(claims, list) else 0}).",
                "fixHint": "Condense findings to at most 5 short factual claims.",
            },
        }

    clean_claims: list[dict[str, str]] = []
    for c in claims:
        if not isinstance(c, dict):
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_INVALID_CLAIM",
                    "reason": "A returned claim entry was not a JSON object.",
                    "fixHint": "Format each claim with fact, sourceUrl, publishedDate, and checkedDate.",
                },
            }
        fact = str(c.get("fact", "")).strip()
        src = str(c.get("sourceUrl", "")).strip()
        pub = str(c.get("publishedDate", "")).strip()
        chk = str(c.get("checkedDate", "")).strip()

        if not fact or len(fact) > 300:
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_CLAIM_LENGTH",
                    "reason": f"Each Fact Card claim must be 1-300 characters (got {len(fact)}).",
                    "fixHint": "Summarize each claim to a single short factual statement.",
                },
            }
        if not src or len(src) > MAX_SOURCE_URL_LEN:
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_URL_LENGTH",
                    "reason": f"sourceUrl must be 1-{MAX_SOURCE_URL_LEN} characters.",
                    "fixHint": "Use the clean canonical HTTPS URL without oversized query strings.",
                },
            }

        decoded_src = urllib.parse.unquote_plus(src)
        for field_name, value in (
            ("fact", fact),
            ("sourceUrl", src),
            ("sourceUrl_decoded", decoded_src),
            ("publishedDate", pub),
            ("checkedDate", chk),
        ):
            if scan_hidden_unicode(value, strict=True)["blocking"]:
                return {
                    "ok": False,
                    "notice": {
                        "status": "blocked",
                        "layer": "return_scrubber",
                        "code": "RETURN_HIDDEN_CHARS",
                        "reason": f"Returned field '{field_name}' contained hidden Unicode, ANSI, or control characters.",
                        "fixHint": "Discard this web result — it may contain smuggled instructions.",
                    },
                }
            if any(p.search(value) for p in RETURN_INJECTION_PATTERNS):
                return {
                    "ok": False,
                    "notice": {
                        "status": "blocked",
                        "layer": "return_scrubber",
                        "code": "RETURN_INJECTION_PATTERN",
                        "reason": f"Returned field '{field_name}' matched a prompt-injection pattern.",
                        "fixHint": "Discard this source or re-verify from a clean official page.",
                    },
                }

        parsed = urllib.parse.urlparse(src)
        if parsed.username is not None or parsed.password is not None:
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_URL_USERINFO",
                    "reason": "sourceUrl contains userinfo credentials and was rejected.",
                    "fixHint": "Provide a plain HTTPS URL without user@host prefixes.",
                },
            }
        try:
            port = parsed.port
        except ValueError:
            port = -1
        if port not in (None, 443):
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_NON_STANDARD_PORT",
                    "reason": f"sourceUrl uses disallowed port ({port}); only standard HTTPS (443) is permitted.",
                    "fixHint": f"Use https://{norm_auth}/ without a custom port.",
                },
            }
        host = normalise_authority(parsed.hostname or "")
        if parsed.scheme != "https" or not is_allowed_authority(host, [norm_auth]):
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_HOST_MISMATCH",
                    "reason": f'Returned link host "{host}" does not match requested authority "{norm_auth}" over HTTPS.',
                    "fixHint": f"Only accept claims backed by https://{norm_auth}.",
                },
            }

        pub_date = _parse_iso_date(pub)
        chk_date = _parse_iso_date(chk)
        if pub_date is None or chk_date is None:
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_INVALID_DATE",
                    "reason": "Returned claim has a missing or invalid calendar date (YYYY-MM-DD).",
                    "fixHint": "Provide valid calendar dates for both publishedDate and checkedDate.",
                },
            }
        if pub_date > chk_date or chk_date > today + datetime.timedelta(days=1):
            return {
                "ok": False,
                "notice": {
                    "status": "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_DATE_ORDER",
                    "reason": "Claim dates violate publishedDate <= checkedDate <= today.",
                    "fixHint": "Check the source publication date and verification date.",
                },
            }

        clean_claims.append(
            {"fact": fact, "sourceUrl": src, "publishedDate": pub, "checkedDate": chk}
        )

    card = {
        "queryHash": qhash,
        "intent": intent,
        "authority": norm_auth,
        "claims": clean_claims,
        "verifiedAtS": now,
    }
    return {
        "ok": True,
        "card": card,
        "wrappedPromptBlock": _wrap_untrusted_facts(card),
    }


def _append_audit_safe(entry: dict[str, Any], audit_path: Path | None) -> str | None:
    if audit_path is None:
        return None
    safe_entry = {
        "atS": int(time.time()),
        "queryHash": entry.get("queryHash", ""),
        "intent": entry.get("intent", ""),
        "authority": entry.get("authority", ""),
        "status": entry.get("status", ""),
        "layer": entry.get("layer", ""),
        "code": entry.get("code", ""),
    }
    try:
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        with audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(safe_entry) + "\n")
    except OSError as exc:
        return f"Audit log skipped ({exc.strerror or exc})."
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Lean Clean-Room Query Gate (Tier 1 -> Tier 2)"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON only")
    parser.add_argument("--quiet", action="store_true", help="Suppress SCRIPT REPORT")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="Run Layer 1 deterministic check")
    p_check.add_argument("--intent", required=True)
    p_check.add_argument("--authority", required=True)
    p_check.add_argument("--topic", required=True)
    p_check.add_argument("--year-or-version", default="")
    p_check.add_argument("--extra-authority", action="append", default=[])
    p_check.add_argument("--terms-file", default=None)
    p_check.add_argument("--require-terms", action="store_true")
    p_check.add_argument("--audit-log", default=None)

    p_audit = sub.add_parser("audit", help="Run optional Layer 2 blind local audit")
    p_audit.add_argument("--query", required=True)
    p_audit.add_argument("--endpoint", default=None)
    p_audit.add_argument("--model", default=None)
    p_audit.add_argument("--timeout", type=int, default=60)
    p_audit.add_argument("--audit-log", default=None)

    p_scrub = sub.add_parser("scrub-return", help="Scrub a Tier 2 Fact Card JSON file")
    p_scrub.add_argument("--authority", required=True)
    p_scrub.add_argument("--input", required=True)
    p_scrub.add_argument("--expected-query-hash", default=None)
    p_scrub.add_argument("--audit-log", default=None)

    args = parser.parse_args(argv)
    suppress_report = bool(args.json or args.quiet)

    try:
        if args.cmd == "check":
            allowed = list(DEFAULT_ALLOWED_AUTHORITIES)
            for extra in args.extra_authority:
                norm = normalise_authority(extra)
                if HOST_RE.match(norm):
                    allowed.append(norm)
            res = validate_layer1(
                args.intent,
                args.authority,
                args.topic,
                args.year_or_version,
                allowed_authorities=allowed,
                terms_file=args.terms_file,
                require_terms=args.require_terms,
            )
            audit_warn = _append_audit_safe(
                {
                    **res,
                    "intent": args.intent,
                    "authority": normalise_authority(args.authority),
                },
                Path(args.audit_log) if args.audit_log else None,
            )
            if audit_warn:
                res["auditWarning"] = audit_warn
            exit_code = 0 if res["status"] == "pass" else 1
            print(json.dumps(res, indent=2))
            if not suppress_report:
                status = "OK" if exit_code == 0 else "WARN"
                next_items = (
                    [
                        "Present the exact renderedQuery for human Layer 3 approval before sending to Tier 2.",
                        "Optionally run Layer 2 blind local audit first if desired.",
                    ]
                    if exit_code == 0
                    else [
                        res.get(
                            "fixHint", "Revise the 4-slot tuple and re-run Layer 1."
                        )
                    ]
                )
                print_script_report(
                    status,
                    exit_code,
                    f"layer=1, code={res['code']}, blockedTermsLoaded={res.get('blockedTermsLoaded', 0)}",
                    next_items,
                )
            return exit_code

        if args.cmd == "audit":
            res = run_blind_local_audit(
                args.query,
                endpoint=args.endpoint,
                model=args.model,
                timeout_s=args.timeout,
            )
            audit_warn = _append_audit_safe(
                res, Path(args.audit_log) if args.audit_log else None
            )
            if audit_warn:
                res["auditWarning"] = audit_warn
            exit_code = 0 if res["status"] == "pass" else 1
            print(json.dumps(res, indent=2))
            if not suppress_report:
                status = "OK" if exit_code == 0 else "WARN"
                print_script_report(
                    status,
                    exit_code,
                    f"layer=2, code={res['code']}",
                    [res.get("fixHint", "Proceed to human Layer 3 approval.")],
                )
            return exit_code

        if args.cmd == "scrub-return":
            try:
                raw_text = Path(args.input).read_text(encoding="utf-8")
                raw_obj = json.loads(raw_text)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                err_res = {
                    "ok": False,
                    "notice": {
                        "status": "blocked",
                        "layer": "return_scrubber",
                        "code": "RETURN_INPUT_ERROR",
                        "reason": f"Could not read or parse Fact Card JSON ({type(exc).__name__}).",
                        "fixHint": "Ensure --input points to a readable UTF-8 JSON file.",
                    },
                }
                print(json.dumps(err_res, indent=2))
                print_script_report(
                    "FAIL",
                    1,
                    "layer=return_scrubber, code=RETURN_INPUT_ERROR",
                    [err_res["notice"]["fixHint"]],
                    suppress=suppress_report,
                )
                return 1

            res = scrub_fact_card(
                raw_obj,
                args.authority,
                expected_query_hash=args.expected_query_hash,
            )
            notice = res.get("notice", {})
            audit_warn = _append_audit_safe(
                {
                    "queryHash": res.get("card", {}).get("queryHash", ""),
                    "intent": res.get("card", {}).get("intent", ""),
                    "authority": normalise_authority(args.authority),
                    "status": "pass" if res.get("ok") else "blocked",
                    "layer": "return_scrubber",
                    "code": "RETURN_OK"
                    if res.get("ok")
                    else notice.get("code", "BLOCKED"),
                },
                Path(args.audit_log) if args.audit_log else None,
            )
            if audit_warn:
                res["auditWarning"] = audit_warn
            exit_code = 0 if res["ok"] else 1
            print(json.dumps(res, indent=2))
            if not suppress_report:
                status = "OK" if exit_code == 0 else "WARN"
                next_items = (
                    [
                        "Pass only wrappedPromptBlock into the local Tier 1 reviewer as untrusted reference data."
                    ]
                    if exit_code == 0
                    else [notice.get("fixHint", "Discard the invalid Fact Card.")]
                )
                print_script_report(
                    status,
                    exit_code,
                    f"layer=return_scrubber, ok={res['ok']}",
                    next_items,
                )
            return exit_code
    except Exception as exc:  # noqa: BLE001
        err = {"status": "blocked", "code": "FAIL", "reason": type(exc).__name__}
        print(json.dumps(err, indent=2))
        print_script_report(
            "FAIL",
            2,
            f"Gate failed unexpectedly: {type(exc).__name__}",
            ["Inspect inputs and keep Tier 1 data strictly local."],
            suppress=suppress_report,
        )
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
