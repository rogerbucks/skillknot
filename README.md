# SkillKnot (v2)

SkillKnot is a lean, vendor-neutral collection of **9 reusable skills** in the
[Agent Skills format](https://agentskills.io/specification). Earlier v1 skills and apps are preserved
on the `v1-claude-archive` Git tag.

## Skills

- `innovate` — Kill-a-Step, Reuse-First, and 3-lens reframe loop for open-ended architecture,
  workflow design, or stuck problems.
- `adversarial-review` — Three-tier privacy-gated red-team reviewer: routes private Tier 1 items to
  a local OpenAI-compatible model and cloud-safe Tier 2 items to an isolated strong subagent. Covers
  code/PR/architecture, email/comms (using an optional `~/.config/skillknot/voice.md` overlay), and
  strategic plans.
- `apple-reminders` — Token-lean, fail-closed macOS Apple Reminders `EventKit` CLI and compact stdio
  MCP server driven by a local `~/.config/skillknot/apple-reminders.md` allowlist and routing
  overlay.
- `handoff` — Runs a deterministic repo/worktree/session preflight check (`handoff_check.py`),
  sweeps decisions, findings, open questions, and next steps from chat to disk, syncs docs,
  verifies, reports (with optional Antigravity session stats splitting `user_actions` from
  `agent_diagnostics`), prompts plainly on open items, confirms before committing/pushing or
  updating any linked GitHub Project, and finishes with an explicit `Handoff done` close-out status
  (`handoff` first, then compact second).
- `ownership-map` — Climbs corporate registries to ultimate control, maps sister assets, and
  separates aligned interest from proven coordination.
- `taxonomy-review` — Measures folder, category, or tag balance and proposes merges or splits
  without moving files unasked.
- `polish-document` — Turns rough captures into clear documents across five ordered passes: gaps,
  review, formatting, diagrams, and hand-off.
- `document-synthesis` — Privacy-gated, resumable multi-document synthesis with deterministic
  preflight, citation checks, low-trust source landing, and an Antigravity `run_workflow` adapter.
- `plan-roadmap` — Canonical GitHub-issue roadmap sequencing (`roadmap-v1` JSON) with a
  zero-dependency HTML renderer (`render_roadmap.py`) that refreshes live issue/PR states and
  identifies the next outstanding stage (`--next`).

## Personal overlays (never committed)

Keep personal voice samples, house standards, list allowlists, and default folder paths outside this
public repo at `~/.config/skillknot/<skill>.md` (and `~/.config/skillknot/voice.md` for
`adversarial-review`).

## Install into Antigravity

```sh
./scripts/install-antigravity.sh
```

Copies standalone skills under `plugins/*/skills/*` (`SKILL.md`, `references/`, and `scripts/`) into
`~/.gemini/config/skills/<name>/`, the reviewer agent into `~/.gemini/config/agents/`, and plugins
declaring `antigravity/plugin.json` (such as `apple-reminders` with its stdio MCP server) into
`~/.gemini/config/plugins/<name>/`. Run it again to update: each folder is replaced whole, and a
copy that differed is kept under `~/.local/state/skillknot/backups/`. Nothing under
`~/.config/skillknot/` is modified.

## Checks

```sh
python3 scripts/tidy.py
python3 scripts/check.py --history
python3 scripts/links.py
python3 -m unittest discover -s scripts -p "test_*.py"
```
