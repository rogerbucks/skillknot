---
name: innovate
description: Use when the user asks how to design, simplify, rethink, or solve an open-ended architecture, workflow, or stuck problem where conventional options feel heavy, expensive, or repetitive. Do not activate for simple lookups, confirmations, or small mechanical fixes.
license: MPL-2.0
compatibility: Works in any agent harness. Needs no scripts or external tools. Reads an optional personal overlay from ~/.config/skillknot/innovate.md.
---

# innovate: kill-a-step, reframe, and filter by real constraints

Use this four-step loop to avoid textbook defaults while keeping proposals grounded and durable.
Read `~/.config/skillknot/innovate.md` first if it exists for personal constraints or defaults.

## Steps

1. **Kill-a-step and reuse-first audit**
   - Before proposing anything new, inspect existing repositories, goals, tools, and open files.
   - Ask explicitly: *Can we delete this step entirely, swap one thin seam, or reuse an asset that already exists?*

2. **Diverge across three lenses**
   - **Challenge a hidden assumption:** Which constraint is treated as fixed when it is actually negotiable?
   - **Borrow across domains:** How would aviation checklists, Unix pipes, games, or lean manufacturing solve this?
   - **Invert failure:** What guarantees failure (lock-in, sprawl, manual upkeep, hallucinations), and how do we design the opposite?

3. **Filter against real constraints**
   - Respect privacy boundaries (local-only private tier vs. cloud-safe tier).
   - Prefer the cheapest effective layer: deterministic script, then local model, then fast model, then strongest model.
   - Keep data in open formats with low ongoing upkeep and zero vendor lock-in.
   - Cut anything clever that is fragile.

4. **Present as a visual decision packet**
   - Lead with a compact diagram or tradeoff table in plain language, with exact technical details tucked cleanly alongside.
   - Include: problem, one recommendation, distinct options (at least one reframe or asymmetric option), key context, and what happens if not done.
   - Name human vs. agent actions explicitly.

## Validation

- Confirm the recommendation names at least one deleted step or reused asset, or states plainly why none exists.
- Confirm the option set is not limited to minor variations of one textbook answer.
