# Clean-Room Query Protocol (lean Tier 1 to Tier 2 bridge)

When a `tier1_local` review depends on fast-changing public facts, never send raw private text or
free-form LLM sentences to a cloud provider or web search. Use `scripts/gate.py` (deterministic
Layer 1 + optional blind Layer 2 + mandatory Layer 3 human approval + hardened return scrubber).
In the commands below, `<skill_dir>` is the folder that holds this skill's `SKILL.md`.

## 1. Skip when live facts are unnecessary

- **Skip lenses:** Never run outbound lookups for prose, voice, style, or pure-logic reviews.
- **Human rate limit:** Present every outbound query for explicit human approval at Layer 3. No
  automatic cache, per-review budget counter, or auto-approve switch is enabled in this lean gate.

## 2. Layer 1: deterministic 4-slot schema (`gate.py check`)

The local model drafts only a structured 4-slot tuple — deterministic code renders the search
string:

```json
{
  "intent": "official_rules",
  "authority": "example.gov",
  "topic": "superannuation concessional cap",
  "yearOrVersion": "2026-27"
}
```

```bash
python3 "<skill_dir>/scripts/gate.py" check \
  --intent official_rules \
  --authority ato.gov.au \
  --topic "superannuation concessional cap" \
  --year-or-version 2026-27 \
  [--extra-authority example.gov] \
  [--terms-file ~/.config/skillknot/blocked-terms.md] \
  [--require-terms] \
  [--audit-log /path/to/audit.jsonl]
```

### Allowlisted intents

| Intent | Covers (primary sources only) |
| --- | --- |
| `official_rules` | Government, tax, statutory deadlines, privacy/consumer law |
| `version_changelog` | Library, runtime, or API versions, deprecations, breaking changes |
| `security_advisory` | CVEs, vendor security bulletins, end-of-life dates |
| `pricing_quota` | Vendor pricing, plan tiers, API rate limits, SLAs |
| `standard_spec` | RFCs, W3C, OWASP, WCAG, ISO, IEC, AS/NZS, BS, NIST specs |
| `license_terms` | Open-source license compatibility, API terms, data-retention rules |
| `entity_registry` | Public corporate, charity, or regulator filings |
| `safety_recall` | Official product recalls, safety alerts, regulator scam warnings |

### Deterministic rejection rules (fail-closed)

Block before anything leaves the machine if:

- Any hidden Unicode, variation selector, ANSI escape, or control character appears anywhere in the
  tuple (strict check via `_common.py`).
- `intent` is outside the 8 allowlisted intents.
- `authority` is not an exact match or subdomain of the official primary-source allowlist (user-hosted
  domains such as public code hosting or package indexes are excluded). Use `--extra-authority` only
  for vetted official primary domains.
- `topic` is outside 2–8 words (`<=80` chars), or contains emails, local paths, currencies or
  shorthand amounts (`GBP`, `AUD`, `412k`), credentials, high-entropy tokens (pure lowercase words
  and hyphenated phrases like `cross-border-disclosure` are allowed), local blocked terms
  (`~/.config/skillknot/blocked-terms.md`, matched on word boundaries), or red-flag phrasing.
- Arbitrary 4+ digit numbers appear in `topic`. Under `standard_spec` and `security_advisory` only,
  recognized IDs (`ISO 27001`, `ISO/IEC 42001`, `AS/NZS 3000`, `AS 1428`, `BS 7671`, `RFC 9110`,
  `NIST SP 800-53`, `NIST AI 600-1`, `WCAG 2.2`, `CVE-YYYY-NNNN`) are permitted.
- `yearOrVersion` (when present) is not a valid year (`1990`–`2099`), valid fiscal range
  (`YYYY-YY` or `YYYY-YYYY`), or semver (`vX.Y.Z`).

Pass `--require-terms` to fail closed if `~/.config/skillknot/blocked-terms.md` is missing or
unreadable. Without `--require-terms`, `gate.py` still reports `blockedTermsLoaded` and any read
warning explicitly.

## 3. Layer 2 (optional): blind local safety auditor (`gate.py audit`)

Optionally send **only** the rendered 1-line query (zero private context) to a loopback-only local
endpoint with HTTP redirects and proxies disabled:

```bash
python3 "<skill_dir>/scripts/gate.py" audit --query "<renderedQuery>" [--timeout 60]
```

Reasoning tags (`<think>...</think>`) and markdown code fences are stripped before strict JSON
parsing of `{"verdict":"PASS"|"REFRAME"|"BLOCK","reason":"...","saferTopic":"..."}`. Fails closed
if non-loopback, redirected, invalid scheme, unreachable, or malformed.

## 4. Layer 3: human approval & Tier 2 handoff contract

1. Show the exact `renderedQuery` (never raw `tier1_local` text) and wait for explicit human
   approval before running any Tier 2 / Tier 3 web lookup.
2. Run the approved lookup inside an isolated read-only research subagent. Because read-only
   subagents cannot write files, the subagent returns **strict Fact Card JSON text** in its reply
   (`intent`, `queryHash` echoed from Layer 1, and `claims[]`).
3. The orchestrator saves that JSON to a temporary file and runs `gate.py scrub-return`.

## 5. Return-path scrubber (`gate.py scrub-return`)

```bash
python3 "<skill_dir>/scripts/gate.py" scrub-return \
  --authority ato.gov.au \
  --input /path/to/fact_card.json \
  --expected-query-hash <layer1_query_hash>
```

Enforces fail-closed checks on every returning Fact Card before entering `tier1_local`:

- Valid UTF-8 JSON object (unreadable/malformed input returns a structured error notice, never a
  traceback).
- `intent` on the 8-intent allowlist and `queryHash` is a valid 64-character SHA-256 hex matching
  `--expected-query-hash` when supplied.
- 1–5 claims, each `1`–`300` characters, `sourceUrl` `<=512` characters.
- `sourceUrl` must be `https://`, match the requested `authority` (exact host or subdomain), carry
  no `username`/`password` userinfo, and use no non-443 port.
- Both raw and URL-decoded `sourceUrl`, plus `fact`, `publishedDate`, and `checkedDate`, must pass
  strict hidden-Unicode and prompt-injection checks (including blocking delimiter tags).
- `publishedDate` and `checkedDate` must be real calendar dates (`YYYY-MM-DD`) with
  `publishedDate <= checkedDate <= today`.
- Emits `wrappedPromptBlock` wrapped in `<untrusted_reference_facts>` ...
  `</untrusted_reference_facts>` delimiters. Pass only that wrapped block to `omlx_review.py
  --context-facts`.

## 6. Transparent notices & audit log

By default, every subcommand prints JSON plus a `=== SCRIPT REPORT ===` footer summarizing the
status, layer, rule code, `blockedTermsLoaded`, and concrete next action (pass `--json` or `--quiet`
to suppress the footer for machine piping). Pass `--audit-log <path>` to append metadata-only JSONL
records across `check`, `audit`, and `scrub-return`.
