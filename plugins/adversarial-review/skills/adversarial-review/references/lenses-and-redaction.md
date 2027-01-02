# Tier 1 Runner, Redaction & Review Lenses

Extended guidance for [SKILL.md](../SKILL.md). Zero private text may leave a `tier1_local`
boundary without explicit redaction and human approval.

## 1. Local loopback review (`scripts/omlx_review.py`)

Use `scripts/omlx_review.py` when `preflight.py` classifies inputs as `tier1_local` (or when
testing a local endpoint directly). It reads inputs locally, calls only an explicit loopback
OpenAI-compatible endpoint (`127.0.0.1`, `localhost`, or `::1`) with HTTP redirects and proxies
disabled, writes the critique to a `0o600` file, and prints only a safe JSON status plus
`=== SCRIPT REPORT ===` (zero private echo to stdout).

```bash
python3 "<skill_dir>/scripts/omlx_review.py" \
  --input <path> \
  --lens code|comms|strategy|ai \
  [--voice-file <path>] \
  [--context-facts <scrubbed_facts_file>] \
  [--out <local_report_path>] \
  [--endpoint http://127.0.0.1:<port>/v1/chat/completions] \
  [--model <local_model_id>] \
  [--timeout 120] \
  [--prune] \
  [--json | --quiet]
```

- **Environment variables:** `LOCAL_LLM_URL` and `LOCAL_LLM_MODEL` override the default loopback
  endpoint and model when `--endpoint` / `--model` are omitted.
- **Fail-closed:** If the loopback server is unreachable, redirects, or returns an error, stop and
  report **BLOCKED**. Never fall back to a cloud model or cloud subagent.
- **Symlinks & permissions:** Output paths refuse symlinks (`is_symlink()` / `O_NOFOLLOW`) and are
  written with `0o600` permissions (defaulting under `~/.local/state/skillknot/reviews/`).

## 2. Redaction promotion (`scripts/redact.py`)

For non-credential documents outside private folders (contracts, notices, statements, invoices, or
voice guides) that hold only structured identifiers and listed blocked terms, `redact.py` can build
a scrubbed copy eligible for `tier2_trusted` review:

```bash
python3 "<skill_dir>/scripts/redact.py" \
  --input <path> \
  --out <scrubbed_path> \
  [--map-out <local_map.json>] \
  [--terms-file ~/.config/skillknot/blocked-terms.md]
```

- **Typed placeholders:** Replaces Australian TFNs (`[TFN_1]`), BSBs (`[BSB_1]`), bank accounts
  (`[ACCT_1]`), Luhn-valid card numbers (`[CARD_1]`), emails (`[EMAIL_1]`), phone numbers
  (`[PHONE_1]`), home/local paths (`[PATH_1]`), and words from `blocked-terms.md` (`[BLOCKED_1]`).
- **Fail-closed refusals:** Refuses symlinks, files under `private/` / `secret/` / `quarantine/`,
  credential or key filenames, raw secret patterns, personal identity/health records (DOB, Medicare,
  diagnoses), a missing `blocked-terms.md`, any existing `--out` / `--map-out` file, and files where
  nothing was replaced. Never bypass a refusal.
- **Limitations:** Does not detect unlisted names, street addresses, or identifying prose. Always
  have the user read and approve `--out`, re-run `preflight.py` on `--out` with
  `--sensitivity general`, pass **only** the approved `--out` copy to `tier2_trusted` (never the
  original), and keep `--map-out` strictly local (`0o600`).

## 3. Cross-cutting standards & external baselines

- **Skip when irrelevant:** Silently skip for casual internal notes or purely personal prose.
- **Scope:** Match the artifact against formal standards (`ISO`, `IEC`, national standards such as
  `AS`/`AS/NZS` or `BS`), technical specs (`RFC`, `OWASP`, `WCAG`, `NIST`), statutory/regulatory
  codes, and established industry playbooks. Use jurisdiction defaults from
  `~/.config/skillknot/adversarial-review.md` (otherwise international defaults plus any
  jurisdiction named in the draft).
- **Pragmatic & adaptive:** Surface high-leverage standards that simplify the design or prevent a
  concrete failure mode; go clause-by-clause only when high-stakes or compliance-targeted.
- **Anti-hallucination rule:** Never invent clause numbers from memory. When a standard is paywalled
  or unread in full, cite only the standard ID plus the principle or failure mode and tag exact
  clauses `Verify in full text (paywalled/unverified)`.

## 4. Extended rubric for Lens B, Lens C & Lens D

### Lens B: email or comms

- **Voice rule:** Load a voice guide (`voice.md` / `*-voice.md`) only in `tier2_trusted` (vetted
  paid/no-training providers) or `tier1_local` (`omlx_review.py --voice-file`). Never send a voice
  guide to `tier3_public`, public repositories, or untrusted providers. If absent, skip voice
  matching rather than guessing.
- **Rubric:**
  - **Target audience:** How will this exact recipient read it under time pressure?
  - **Voice fit (when voice file loaded):** Authentic or generic filler? Flag cliches and hedging.
  - **Understandability:** Plain language first, explicit ask/owner/deadline upfront, no text dump.
  - **Misread risk:** What happens if forwarded out of context or read defensively?

### Lens C: strategy, plan, ops, and specs

- **Scope:** Strategic plans, runbooks, workflows, policies, and non-code technical, hardware, or
  process specs.
- **Pre-mortem:** Six months later, this failed — what actually killed it?
- **Deterministic vs. AI split:** For workflows, runbooks, and skills, flag steps left to prompt
  honor systems that should be enforced by deterministic scripts, checks, or hooks.
- **Invariants:** Vendor lock-in, hidden recurring costs, unchallenged assumptions, excessive manual
  upkeep, safety/compliance gaps, and simpler reuse-first or standards-based alternatives.

### Lens D: AI skills, prompts, MCP tools, and agent CLIs

- **Hot-path prompt budget:** Keep always-loaded instructions (`SKILL.md`, `AGENTS.md`,
  `CLAUDE.md`, `GEMINI.md`, agent definitions) `<=6 KB` with detailed schemas, examples, and
  walkthroughs offloaded to lazy `references/`.
- **Tool & CLI projection:** Flag unbounded list/dump tool outputs, unfiltered full-file dumps, and
  chatty logs that waste context; require pagination, field projection, or summary output shapes.
- **Compute tiering:** Check that work uses the cheapest effective layer (`script -> local
  loopback -> fast model -> frontier model`) and does not burn frontier tokens on deterministic
  checks or mechanical edits.
- **Compression fidelity & output signal:** Verify that slimming never weakens privacy tiers,
  security checks, receipt gates, or accuracy invariants, and require direct verdict-first review
  output with zero preamble, closing recap, or pasted input excerpts.
