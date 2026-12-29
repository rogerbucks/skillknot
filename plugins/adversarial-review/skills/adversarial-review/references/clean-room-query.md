# Clean-Room Query Protocol (Tier 1 to Tier 2 bridge)

When a Tier 1 (private / local) review depends on fast-changing public facts, never send raw Tier 1
text or free-form LLM sentences to Tier 2. Use this deterministic 3-layer outbound gate and
return-path scrubber instead.

## 1. Skip when live facts are unnecessary

- **Skip lenses:** Never run outbound lookups for prose, voice, style, or pure-logic reviews.
- **Local TTL Fact Cache:** Key cached Fact Cards by the SHA-256 hash of the canonical 4-slot tuple
  (`intent|authority|topic|year_or_version`). A fresh cache hit serves immediately with zero web
  queries and does not count against the per-review budget.
- **Per-review budget cap:** Cap unique outbound lookups at **3 per review** by default. Require an
  explicit human override before allowing extra queries.

## 2. Outbound 4-slot schema (Layer 1: deterministic gate)

The local model drafts **only** a structured 4-slot tuple — deterministic code renders the search
string, never raw model prose:

```json
{
  "intent": "official_rules",
  "authority": "example.gov",
  "topic": "superannuation concessional cap",
  "yearOrVersion": "2026-27"
}
```

### Allowlisted intents and default cache TTLs

| Intent | Covers (primary sources only) | Default TTL |
| --- | --- | --- |
| `official_rules` | Government, tax, statutory deadlines, privacy/consumer law | 30 days |
| `version_changelog` | Library, runtime, or API versions, deprecations, breaking changes | 7 days |
| `security_advisory` | CVEs, vendor security bulletins, end-of-life dates | 24 hours |
| `pricing_quota` | Vendor pricing, plan tiers, API rate limits, SLAs | 14 days |
| `standard_spec` | RFCs, W3C, OWASP, WCAG, ISO, protocol/file specs | 90 days |
| `license_terms` | Open-source license compatibility, API terms, data-retention rules | 30 days |
| `entity_registry` | Public corporate, charity, or regulator filings | 30 days |
| `safety_recall` | Official product recalls, safety alerts, regulator scam warnings | 7 days |

### Deterministic rejection rules (fail-closed)

Block before anything leaves the machine if:

- Invisible or control Unicode characters appear anywhere in the tuple.
- `intent` is outside the 8 allowlisted intents.
- `authority` is not an exact match or subdomain of the configured primary-source domain allowlist.
- `topic` is outside 2–8 plain words (<=80 chars), or contains emails, file paths, currency
  amounts, long numbers (4+ digits), credentials, high-entropy tokens, local blocked terms, or
  evasion/exploitation/unsafe phrasing.
- `yearOrVersion` (when present) does not match `YYYY`, `YYYY-YY`, or `v?X.Y(.Z)`.

## 3. Blind local safety auditor (Layer 2) and human approval (Layer 3)

- **Layer 2 (Blind local auditor):** Send **only** the rendered 1-line query (zero private context)
  to a fresh, zero-history local model call on loopback. Require compact JSON:
  `{"verdict":"PASS"|"REFRAME"|"BLOCK","reason":"...","saferTopic":"..."}`. Fail closed if the
  local endpoint is unreachable, non-loopback, or returns invalid JSON. Any `REFRAME` loops back
  through Layer 1.
- **Layer 3 (Human approval):** Present the exact 1-line query for human sign-off before sending to
  Tier 2 by default. A user config switch may opt specific low-risk technical intents into
  auto-approval once trusted.

## 4. Return-path scrubber (Tier 2 to Tier 1)

Every returning Tier 2 answer must arrive as a strict **Fact Card** and pass deterministic
scrubbing before entering the local Tier 1 context:

- **Size cap:** 1–5 claims, each <=300 characters.
- **Primary host match:** Every `sourceUrl` must use `https://` and match the requested `authority`
  (exact host or subdomain).
- **Dates required:** Every claim must include `publishedDate` and `checkedDate` (`YYYY-MM-DD`).
- **Injection & hidden-char defence:** Reject any hidden Unicode characters or prompt-injection
  directives. Wrap clean cards in `<untrusted_reference_facts>` data delimiters.

## 5. Transparent in-chat root-cause notices

Whenever the gate skips, serves from cache, requests approval, reframes, or blocks, emit a short
plain-English notice naming the **status**, **layer**, **rule code**, **root cause**, and
**concrete fix hint** — never echoing raw Tier 1 text.
