---
name: innovate
description: Use when asked to design, simplify, rethink, or solve an open-ended architecture, workflow, or stuck problem; skip for simple lookups or small fixes.
license: MPL-2.0
compatibility: Works in any agent harness. Needs no scripts or external tools. Reads ~/.config/skillknot/innovate.md if present.
---

# innovate: kill-a-step, reframe, and filter by real constraints

Use this four-step loop to avoid textbook defaults while keeping proposals grounded and durable.
Read `~/.config/skillknot/innovate.md` first if present for personal constraints or defaults.

## Steps

1. **Kill-a-step and reuse-first audit**
   - Inspect existing repos, goals, tools, and open files before proposing anything new.
   - Ask: *Can we delete this step, swap one thin seam, or reuse an existing asset?*

2. **Diverge across three lenses**
   - **Challenge a hidden assumption:** Which constraint treated as fixed is negotiable?
   - **Borrow across domains:** How would aviation checklists, Unix pipes, games, or lean manufacturing solve this?
   - **Invert failure:** What guarantees failure (lock-in, sprawl, manual upkeep, hallucinations), and what is its opposite?

3. **Filter against real constraints**
   - Enforce privacy boundaries (local-only private tier vs. cloud-safe tier).
   - Prefer the cheapest effective layer: deterministic script, then local model, then fast model, then strongest model.
   - Keep open formats with low upkeep and zero lock-in; cut fragile cleverness.

4. **Present as a visual decision packet**
   - Lead with a compact diagram or tradeoff table in plain language, with technical details alongside.
   - Include: problem, one recommendation, distinct options (at least one reframe), context, risk if skipped, and explicit human vs. agent actions.

## Validation

- Confirm the recommendation names at least one deleted step or reused asset (or states why none exists).
- Confirm the options include a genuine reframe, not variations of one textbook answer.
