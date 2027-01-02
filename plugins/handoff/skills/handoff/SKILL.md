---
name: handoff
description: Use when wrapping up a session, checking if it is safe to stop, or before compacting or pausing work, to sweep chat items to disk and confirm close-out.
license: MPL-2.0
compatibility: Any agent that can read and write files or notes; no scripts required. Git, PR, and GitHub Project updates require git, gh CLI, and write access. Optional Python 3.9+ scripts/handoff_check.py and scripts/session_stats.py run deterministic repo/worktree/session checks. Reads ~/.config/skillknot/handoff.md.
---

# handoff: end a session with nothing left only in the chat

**Chat is not storage.** Recommendations and next steps left in conversation vanish when it ends.

**Before step 0, read project rules, then `~/.config/skillknot/handoff.md` if present** (names
where decisions, tasks, notes, and checks live). If neither exists, ask once where tasks and
decisions go (default: `decisions/` and `tasks/`).

When Python 3.9+ is available, run the deterministic preflight check upfront as a **starting
snapshot** in one `<1s` pass instead of manual multi-turn status commands:

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/handoff_check.py" --repo <repo> [--worktree <worktree>] [--conversation-id <id>] --quiet
```

Use `--json` for structured output. `handoff_check.py` covers working-tree dirty state, stashes,
unpushed commits on the checked-out `HEAD` (via remote upstream tracking or `HEAD --not --remotes`,
reporting `ahead=unknown` when no remote-tracking refs exist; other local branches are not
scanned), untracked test/temp files, scratch files, and optional session stats; Step 9 still
checks PR and GitHub Project state. Determinism replaces manual local inspection **only for that
opening snapshot**, **never** the sweep, later checks, or close-out steps: record uncaptured
decisions, findings, tasks, and local note/doc updates in Steps 1–6, verify in Step 7, leave
commits, pushes, and any other outward or irreversible actions to Step 9 under its confirmation
rule, and re-run `handoff_check.py` in Step 9 after Steps 1–7 writes and again after **Save**.

```text
0 Scope -> 1 Sweep -> 2 Filter -> 3 Mark -> 4 Release -> 5 Clean up -> 6 Sync docs -> 7 Verify -> 8 Report -> 9 Confirm & close out
```

## 0. Name the scope

Report only on touched files and chat topics; state the scope upfront so the user can correct it:

> *Scope: billing migration, release notes. Tasks outside these are not reported.*

Widen only if asked. Scope filters **reporting**, never what you **write** in step 1.

## 1. Sweep the session

| Chat output | Destination |
| --- | --- |
| **Decision** (choice + rejected options) | Decision record with rejected options and why (1 file/decision) |
| **Finding** (newly established fact) | Dated entry in the relevant note or doc |
| **Next step / recommendation** | **One task per file or tracker item** (a checkbox is a step, not a task) |
| **Open question** | Task tagged as a question (deliberate waits name what they wait for) |
| **Dropped item** | Named in the report so silence is not read as forgotten |

Record reversals as reversals (keep old reasoning). Edit **source files**, never generated roll-ups.
Queue any still-open commits, pushes, or other outward or irreversible actions for Step 9
confirmation rather than executing them during the sweep.

## 2. Filter hard

Write an item only if all three hold: (1) matters in a month, (2) not already recorded (avoid
duplicates), and (3) has an owner/home (if unsure, add one line to an existing note).

## 3. Mark provenance and size

- Separate agent suggestions ("suggested in session, `<date>`") from user decisions.
- Size each task so a fresh session can pick it up and finish it (split past ~10 steps), with a
  stable identifier and explicit blockers.

## 4. Release claims

Release your own locks, leases, or in-progress claims if landed; if unfinished, leave the claim and
state progress. Never release someone else's claim.

## 5. Clean up test files

List throwaway test files created during verification before moving them to trash/archive (never
delete outright unless asked). `handoff_check.py`'s `unreferenced` label only checks tracked files
under `--repo` via `git grep` at the time of the opening snapshot (before Steps 1–4 write new
notes or records). Never trust `unreferenced` alone: re-check references across newly written or
untracked notes, decision/task records, scratch files, and other paths before moving anything, and
keep any file cited as evidence (if unsure, keep and report it).

## 6. Sync docs

Check docs in scope (`README.md`, specs, changelogs, skill/plugin descriptions, config docs) and
update stale commands, paths, or descriptions caused or uncovered in this session (edit source
files, not generated docs).

## 7. Verify

Run the project's checker/tests/lint (or overlay script) **after** sweeping and syncing docs. Fix
failures you own; record failures owned by another session without hiding them.

## 8. Report honestly

**Concise when done — focus on what's needed:**

- Scale the report to what is **still open**. When work is already landed and verified, summarise
  completed work and links in **1–2 lines** and **omit empty sections** (never print `"None"`
  bullets for next tasks, omissions, waits, or optimisations).
- Put attention strictly on **what needs the user**: open decisions/questions, unsaved work,
  blockers, or concrete **Proposed optimisation fixes** (which Step 9 offers to apply or file in
  1 line).

When open items exist, include only the non-empty pieces: **scope** (1 line); **next tasks**
(1 bullet/task, full unshortened ID first, plus what it unblocks); **files written/updated**
(links); **omissions, open choices, and waits** (with dates); and **one recommended next step**
(note any skipped or blocked step).

In Antigravity sessions (when the session transcript log is available), run
`python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --conversation-id <conversation-id> --html`
([references/antigravity.md](references/antigravity.md) — never read raw `transcript.jsonl` into
chat context), save the emitted HTML to `handoff-stats.html` in the conversation's artifact
directory as a user-facing artifact (`UserFacing: true`, `RequestFeedback: false`), and embed it
inline under **Session stats & optimisations** via
`<agent-embed src="file:///<artifact-dir>/handoff-stats.html"></agent-embed>` (falling back to
`--quiet` text mode only in headless CLI sessions without `<agent-embed>`).

Keep the strict audience split between user actions and agent diagnostics:

- The `--html` visual card shows metrics and **user-owned** actions only (`Action needed` for
  `/compact` or starting a fresh thread at `>=150K`, omitted cleanly on valid runs below `150K`).
- Agent-only `agent_diagnostics` (from `handoff_check.py` / `session_stats.py --json`) stay out of
  the visual card; either fix them in scope or offer 1 plain-English yes/no prompt when protected
  config approval is needed.

When `agent_diagnostics` (or repeatable workflow friction surfaced during the session) requires a
durable change, translate it into concrete **Proposed optimisation fixes** naming the specific
skill, runbook, helper script, or command pattern.

## 9. Close-out check & confirmation

After all Steps 1–7 writes complete, run a **fresh** `handoff_check.py` pass (or run `git status`,
`git stash list`, and unpushed-commit checks when Python 3.9+ is unavailable) to inspect current
uncommitted/untracked in-scope edits, stashes, and unpushed commits—never rely on `Needs save: no`
from the pre-Step-0 starting snapshot, because Steps 1–7 may have written or updated files. Also
inspect branch/PR state, linked GitHub Project items, and active sub-threads/drafts (confirm no
secrets, scratch, or out-of-scope edits).

Whenever any unclosed item from the conversation needs user guidance, a choice, or protected-path
approval (including durable skill or config fixes surfaced by `agent_diagnostics`), **prompt the user
explicitly in plain English**. Ask whether to apply the durable tweaks now (or file them as tracked
follow-up tasks/issues). Never silently modify protected user or global configs, hooks, or
`AGENTS.md` without explicit confirmation (even when `~/.config/skillknot/handoff.md` opts into
unattended **Save** for in-scope repo work): list unapplied fixes under
`Handoff done — outstanding actions:` and end with a clear offer to apply or file them. If the user
approves applying a repo, skill, or script fix during Step 9, **re-run Step 7 verification** before
committing or pushing.

**Never commit, push, open/update a PR, or modify a GitHub Project without explicit confirmation**
(unless `~/.config/skillknot/handoff.md` opts into unattended save/push). List what would change and
ask the user to choose:

1. **Save** — commit in-scope changes (per repo branch/sign-off rules), push/open/update PR, update
   linked GitHub Project items
2. **Further work** — keep working in this thread
3. **Log an additional action** — record a follow-up task
4. **Other** — user specifies another direction

If **Save** hits a failing check, conflict, missing auth, or guard refusal, stop and report the
blocker — never force-push or bypass guards. **Never list "Discard" as an option.**

Once **Save** finishes (including an unattended save via `~/.config/skillknot/handoff.md`), or after
Steps 1–7 when nothing appeared to need saving, run a **fresh `handoff_check.py` pass again after
Save** (or `git status`, `git stash list`, and unpushed-commit checks when Python is unavailable) to
verify the final state before outputting `Handoff done`. End the final response with an explicit
**`Handoff done`** status line noting whether any outstanding actions remain for the user to check:

- Clean close-out: `Handoff done — no outstanding actions.`
- Items needing user review or action (uncommitted edits, stashes, or unpushed commits—for
  example when the user declines **Save**—open questions or decisions waiting on the user, skipped
  or blocked steps, out-of-scope edits left untouched, pending PR checks or reviews, or manual
  tracker updates): `Handoff done — outstanding actions:` followed by a concise bullet list of what
  the user needs to check.

Never output `Handoff done` prematurely while waiting on the 4-choice Step 9 confirmation prompt
(or a blocking Step 9 question that has not yet been answered), or when **Save** halts on a
blocker before completing (report `Handoff blocked — <exact blocker>` instead). Declined,
deferred, or optional follow-up items (including unapplied protected-path fix offers) belong under
`Handoff done — outstanding actions:`.

## Compaction order

Run **`handoff` first**, then **`/compact` second**, so decisions, questions, and next steps are
durable on disk before context compresses.

References: [references/antigravity.md](references/antigravity.md) · [references/sources.md](references/sources.md).
