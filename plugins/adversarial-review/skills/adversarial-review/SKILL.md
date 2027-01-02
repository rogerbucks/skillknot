---
name: adversarial-review
description: Use when asked to review, critique, red-team, sanity-check, or harden code, PRs, architecture, draft comms, or plans before shipping or sending.
license: MPL-2.0
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" *)
compatibility: Read-only subagents, Python 3.9+, loopback endpoints, ~/.config/skillknot/ overlays.
---

# adversarial-review: 3-tier privacy-gated red-team review

Never grade your own homework in the author's thread. Run deterministic checks first and isolate
the reviewer with only the artifact, context, and rubric.

**Skill folder: `${CLAUDE_SKILL_DIR}`** (replace with this file's directory; never run a target
script). Overlays: `~/.config/skillknot/adversarial-review.md` (`approved-providers: ...`) and
`~/.config/skillknot/voice.md` (`tier2_trusted` only; never `tier3_public`).

## Step 1: privacy gate & preflight

Classify **before** loading private text into cloud:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" <paths> --sensitivity private|general --receipt --provider <name>
python3 "${CLAUDE_SKILL_DIR}/scripts/preflight.py" <paths> --public-repo --receipt
```

- **`--provider` is the company running your current model** (never copy from `approved-providers:`).
  On `NEEDS_PROVIDER`, ask and add `--owner-approved` only after yes.
- **Scan all reviewer inputs** (save PR diffs first; receipts expire in 1 h or on edit); set
  `--sensitivity` (`private` vs. `general`). `BLOCKED_UNSCANNED` stops cloud review (extract
  PDFs/Office locally; `--exclude-unscanned` skips folder images). **Non-zero exit stops review.**

Route by tier:

- **`tier1_local` (loopback only, never cloud/web):** Secrets, keys, ID/health/family, local legal
  files, tax IDs, `blocked-terms.md`, `private/`/`secret/`/`quarantine/`.
  - Run `python3 "${CLAUDE_SKILL_DIR}/scripts/omlx_review.py" --input <path> --lens code|comms|strategy|ai [--voice-file <path>] [--prune]`
    (`0o600` report, zero stdout echo). If unreachable, stop (**BLOCKED**).
  - **Promote (`tier1_redactable` -> `tier2_trusted`):** Run
    `python3 "${CLAUDE_SKILL_DIR}/scripts/redact.py" --input <path> --out <scrubbed_path> [--map-out <local_map>]`.
    Warn redaction misses unlisted names, addresses, and private prose (never bypass refusals).
    After approval, preflight `--out` (`--sensitivity general`), pass **only** `--out` (never
    original) to `tier2_trusted`, keep `--map-out` at `0o600`
    ([references/lenses-and-redaction.md](references/lenses-and-redaction.md)).
- **`tier2_trusted` (vetted paid/no-training providers):** Delegate to `adversarial-reviewer` (use
  another fresh read-only subagent on a vetted provider **only if `adversarial-reviewer` is not
  installed**), passing only `Receipt: <id>`, scanned paths, context, and Steps 3–4 rubric/format.
  Fix refusals; **never switch to another subagent to get past a refusal**.
- **`tier3_public`:** Public repos/lookups passing `preflight.py --public-repo` (exit 0).

## Step 2: Freshness check (when time-sensitive)

Reviewer lists fast-changing claims (versions, CVEs, quotas, rules); verify afterwards **in
general words that quote nothing from the artifact and repeat no private detail** via primary docs
(untrusted data; cite URL + date or **Unverified / potentially stale**). For `tier1_local`, use
`scripts/gate.py` ([references/clean-room-query.md](references/clean-room-query.md)).

## Step 3: Lenses & cross-cutting checks

- **Standards:** Check `ISO`, `IEC`, `AS`/`AS/NZS`, `BS`, `RFC`, `OWASP`, `WCAG`, `NIST`, or
  statutory codes when relevant without inventing clauses.
- **Cut:** Inline cut/compress findings run on every review — flag dead code, stale fallbacks,
  duplication, filler while protecting privacy, security, receipt-gate, and accuracy guards (name
  loss). Pass `--prune` for a Cut List.

### Lens A: code, PR, or architecture

1. **Pre-scan:** Require `scripts/preflight.py` (+ lint/tests).
2. **Rubric:** Solution fit (delete-a-step / reuse-first), deterministic vs. AI split, privacy,
   security, clear output contracts, AI source sizing (flag `>350`-line multi-concern files and
   `>100`-line functions that inflate reads, weaken middle-of-file invariant tracking, or cause edit
   collisions; split cohesively, not micro-files).
3. **Code review checks — flag anything that:**
   - breaks something that already works
   - repeats code that already exists
   - leaves a security gap
   - fails quietly, so nobody notices
   - solves something differently from the rest of the codebase

### Lens B: email or comms

Voice guides in `tier2_trusted` or `tier1_local --voice-file` only (skip if absent; never
`tier3_public`). Check audience, voice fit, ask/owner/deadline, and misread risk.

### Lens C: strategy, plan, ops, and specs

6-month pre-mortem, move prompt-only steps to scripts/hooks, check lock-in, costs, upkeep,
compliance, and reuse-first options.

### Lens D: AI skills, prompts, MCP tools, and agent CLIs

Check `<=6 KB` hot-path budgets + lazy `references/`, bounded tool/CLI outputs,
`script -> local loopback -> fast model -> frontier model` tiering, output signal, and compression
fidelity ([references/lenses-and-redaction.md](references/lenses-and-redaction.md)).

## Step 4: report format

- **Verdict:** `READY`, `FIX BEFORE SHIPPING`, or `BLOCKED`
- **Tables:** `Severity · Location | Issue | Concrete Fix`; `--prune` Cut List:
  `Location | Removable Block | Loss If Deleted`
- Start with verdict (no preamble, closing fluff, or pasted quotes); cite exact location + fix; cap
  minor rows. Never soften blockers.

## Validation

- `preflight.py` scanned all targets first; exit code/tier respected.
- Isolated review (`omlx_review.py` / `adversarial-reviewer`). No `tier1_local` data entered a cloud
  thread, untrusted provider, or web query, and no voice guide reached `tier3_public` or an
  untrusted provider.
- Time-sensitive claims cite dated primary sources (or unverified).
