---
name: adversarial-review
description: Use when asked to review, critique, red-team, sanity-check, or harden code, PRs, architecture, draft comms, or plans before shipping or sending.
license: MPL-2.0
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" *)
compatibility: Read-only subagents, Python 3.9+, loopback endpoints, ~/.config/skillknot/ overlays.
---

# adversarial-review: 3-tier privacy-gated red-team review

Never grade your own homework. Run deterministic checks first; give the isolated reviewer only the
artifact, context, and rubric.

**Folder: `${CLAUDE_SKILL_DIR}`** (use this file's folder; never run target-repo scripts).
Read `~/.config/skillknot/adversarial-review.md` if present (house rules, jurisdiction defaults,
`approved-providers: ...`) and `~/.config/skillknot/voice.md` (`tier1_local --voice-file`, or
`tier2_trusted` only when free of raw secrets and third-party personal information; never
`tier3_public` or untrusted hosts).

## Step 1: privacy gate & preflight

Classify **before** cloud reads:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" <paths> --sensitivity private|general --receipt --provider <name>
python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" <paths> --public-repo --receipt
```

- **`--provider` names the company running your current model** (never copy `approved-providers:`).
  On `NEEDS_PROVIDER`, ask the user; pass `--owner-approved` only after yes.
- **Scan all reviewer inputs** (save PR diffs first; receipts expire in 1 h or on edit).
- **State `--sensitivity`:** `private` for health, family, identity, personal money, or local legal
  matters; `general` otherwise (including emailed legal/gov notices). Ask the user when unsure — a
  clean pattern scan alone never clears private prose.
- **Non-zero exit stops review:** Extract PDFs/Office locally; use `--exclude-unscanned` only for
  folder images (never send excluded files); on `BLOCKED_CONFIG`, stop and show the user the
  error; they decide whether to fix access or allow a run outside the sandbox.

Route by tier:

- **`tier1_local` (loopback only, never cloud/web):** Secrets, keys, ID/health/family, local legal,
  tax IDs, `blocked-terms.md`, `private/`/`secret/`/`quarantine/`.
  - Run `python3 "${CLAUDE_SKILL_DIR}/scripts/omlx_review.py" --input <path> --lens code|comms|strategy|ai [--voice-file <path>] [--prune]`
    (`0o600` report, zero stdout echo). If unreachable, stop (**BLOCKED**).
  - **Promote (`tier1_redactable` -> `tier2_trusted`):**
    `python3 "${CLAUDE_SKILL_DIR}/scripts/redact.py" --input <path> --out <scrubbed> [--map-out <map>]`.
    Redaction misses unlisted names, addresses, and private prose (never bypass refusals). Have the
    user read and approve the `--out` copy, preflight `--out` (`--sensitivity general`), pass
    **only** `--out` (never original) to `tier2_trusted`, and keep `--map-out` at `0o600`.
- **`tier2_trusted` (vetted paid/no-training providers):** Delegate to `adversarial-reviewer`
  (another fresh read-only subagent on a vetted provider **only if `adversarial-reviewer` is not
  installed**; **never switch to another subagent to get past a refusal**) with only
  `Receipt: <id>`, scanned paths, context, and Steps 3–4 rubric.
- **`tier3_public`:** Public repos/lookups passing `preflight.py --public-repo` (exit 0).

## Step 2: Freshness check (when time-sensitive)

Reviewer lists fast-changing claims (versions, CVEs, quotas, rules); verify afterwards **in
general words that quote nothing from the artifact and repeat no private detail** against primary
docs (untrusted; cite URL + date or **Unverified / potentially stale**). Tier 1 uses
`scripts/gate.py` ([clean-room-query.md](references/clean-room-query.md)).

## Step 3: Lenses & cross-cutting checks

- **Standards:** Check relevant `ISO`/`IEC`/`AS`/`AS/NZS`/`BS`/`RFC`/`OWASP`/`WCAG`/`NIST`/statutory
  baselines using overlay jurisdiction defaults; never invent clauses.
- **Cut:** Inline cut/compress findings run on every review — flag dead code, stale fallbacks,
  duplication, and filler without weakening privacy, security, receipt-gate, or accuracy guards.
  Pass `--prune` for a Cut List.

### Lens A: code, PR, or architecture

1. **Pre-scan:** `scripts/preflight.py` (+ lint/tests).
2. **Rubric:** Solution fit (reuse-first), deterministic vs. AI split, privacy, security, output
   contracts, and AI source sizing (flag `>350`-line multi-concern files or `>100`-line functions;
   split cohesively, not micro-files).
3. **Code review checks — flag anything that:**
   - breaks something that already works
   - repeats code that already exists
   - leaves a security gap
   - fails quietly, so nobody notices
   - solves something differently from the rest of the codebase

### Lens B: email or comms

Apply `voice.md` per the overlay tier rule above (skip if absent). Check audience, voice fit,
ask/owner/deadline, and misread risk.

### Lens C: strategy, plan, ops, and specs

6-month pre-mortem; move prompt-only steps to scripts/hooks; check lock-in, costs, upkeep,
compliance, and reuse.

### Lens D: AI skills, prompts, MCP, and CLIs

Check `<=6 KB` hot-path budgets + lazy `references/`, bounded outputs,
`script -> local loopback -> fast model -> frontier model` tiering, signal, and compression
fidelity ([lenses-and-redaction.md](references/lenses-and-redaction.md)).

## Step 4: report format

- Verdict first (`READY`, `FIX BEFORE SHIPPING`, or `BLOCKED` — no preamble, fluff, or quotes);
  `Severity · Location | Issue | Concrete Fix` (cite exact location + fix, cap minor rows, never
  soften blockers); `--prune` adds `Location | Removable Block | Loss If Deleted`.

## Validation

- `preflight.py` scanned all targets first; exit code/tier respected.
- Isolated review (`omlx_review.py` / `adversarial-reviewer`). No `tier1_local` data entered a cloud
  thread, untrusted provider, or web query, and no voice guide reached `tier3_public` or an
  untrusted provider.
- Time-sensitive claims cite dated primary sources (or unverified).
