---
name: adversarial-review
description: Use when the user asks to review, critique, red-team, sanity-check, or harden code, PRs, architecture, draft emails or comms, or strategic plans before shipping or sending. Routes private Tier 1 artifacts strictly to a local model and cloud-safe Tier 2 artifacts to a fresh isolated strong reviewer thread.
license: MPL-2.0
compatibility: Works in any agent harness supporting isolated subagents and local OpenAI-compatible inference endpoints. Reads optional personal overlays from ~/.config/skillknot/.
---

# adversarial-review: two-tier privacy-gated red-team review

Never grade your own homework inside the author's thread. Isolate the reviewer context so it sees
only the artifact, the target context, and the rubric — never the author's excuses.

Read optional personal overlays if they exist:

- `~/.config/skillknot/adversarial-review.md` for house standards, risk appetite, or extra lenses
- `~/.config/skillknot/voice.md` for personal comms voice samples and banned phrases

## Step 1: Privacy tier gate (mandatory first check)

Classify the artifact **before** sending it to any model:

- **Tier 1 (private / confidential):** Financials, credentials, confidential emails, personal PII,
  health or legal records, or anything inside a local-only private directory.
  - **Never** send Tier 1 content to a cloud subagent.
  - Run deterministic local checks first, then send a fresh, zero-history adversarial prompt to the
    user's local OpenAI-compatible inference endpoint (for example, a local MLX server on loopback).
  - If the local endpoint is unreachable, stop and report **BLOCKED** — never fall back to cloud.
- **Tier 2 (cloud-safe):** Public or non-confidential code, docs, plans, or draft comms free of
  Tier 1 data.
  - Run deterministic local checks first (for code), then launch a fresh isolated read-only
    reviewer subagent on the strongest available tier.
  - Pass only the artifact, target context, and rubric. Omit the author's rationale to prevent
    confirmation bias.

## Step 2: Select the context lens

### Lens A: Code, PR, or architecture

1. **Deterministic pre-scan first (free, before any model call):**
   - Scan for secrets, tokens, API keys, personal emails, phone numbers, card numbers, and local
     home-directory paths.
   - For public repositories, confirm no non-public classification markers or backups leaked.
   - Check lint, typecheck, and test output where available.
2. **Adversarial rubric:**
   - **Solution fit:** Did we solve the right problem, over-engineer, or miss a simpler reuse-first
     or delete-a-step path?
   - **Data privacy:** Any Tier 1 to Tier 2 leak, unintended cloud egress, unsafe logging, or
     public-repo exposure?
   - **Security:** Auth, injection, path traversal, credential handling, permission boundaries?
   - **Determinism and optimisation:** Could AI hallucinate math, dates, or parsing that belongs in
     deterministic code? Any algorithmic, memory, or I/O bottleneck?

### Lens B: Email or comms

1. Load `~/.config/skillknot/voice.md` if present and pass it to the reviewer context.
2. **Adversarial rubric:**
   - **Target audience:** How will this exact recipient read it under time pressure?
   - **Author voice:** Does it sound genuinely like the user, or generic corporate filler? Flag
     cliches and hedging.
   - **Understandability:** Plain language first, context and explicit ask upfront, clear owner and
     deadline, no wall of text.
   - **Misread risk:** What happens if forwarded out of context or read defensively?

### Lens C: Strategy or plan

- **Pre-mortem:** Six months later, this failed — what actually killed it?
- **Invariants:** Vendor lock-in, hidden recurring costs, unchallenged assumptions, excessive manual
  upkeep, and missing reuse-first checks.

## Step 3: Report format

- **Verdict line:** `READY`, `FIX BEFORE SHIPPING`, or `BLOCKED`
- **Severity table:**

| Severity | Area | Location or quote | Issue | Concrete fix |
| --- | --- | --- | --- | --- |
| `Blocker` / `High` / `Polish` | Lens area | File and line, or exact quote | Failure mode | Specific change |

- Close with explicit human vs. agent next actions. Never soften blockers to be polite.

## Validation

- Confirm the review ran in an isolated context (local endpoint for Tier 1, fresh subagent for
  Tier 2).
- Confirm deterministic checks ran before model critique on code reviews.
- Confirm no Tier 1 data crossed into a cloud context.
