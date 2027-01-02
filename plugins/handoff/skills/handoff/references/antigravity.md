# Antigravity handoff check & session stats

Before Step 0, run the deterministic `handoff_check.py` helper as a **starting snapshot** to
inspect repositories, the session's sibling worktree, untracked throwaway reference links,
scratch files, and in-process `session_stats` in a single `<1s` pass. During **Step 8 (Report
honestly)**, run `session_stats.py` with `--html` to render the visual card for the user. During
**Step 9 (Close-out check & confirmation)**, re-run `handoff_check.py` after all Steps 1–7 writes
(never relying on `Needs save: no` from the opening snapshot) and **again after Save** before
outputting `Handoff done`.

## Commands

Deterministic check (`--quiet` emits compact text; `--json` emits structured JSON — run before
Step 0 as the starting snapshot, and re-run in Step 9 after Steps 1–7 writes and again after Save):

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/handoff_check.py" --repo <repo> [--worktree <worktree>] [--conversation-id <id>] --quiet
python3 "${CLAUDE_SKILL_DIR}/scripts/handoff_check.py" --repo <repo> [--worktree <worktree>] [--conversation-id <id>] --json
```

Primary Antigravity UI output (`--html` emits a self-contained inline Generative UI widget and suppresses `=== SCRIPT REPORT ===`):

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --conversation-id <conversation-id> --html
```

Save the emitted HTML to `handoff-stats.html` in the conversation's artifact directory using `write_file` with `ArtifactMetadata` (`UserFacing: true`, `RequestFeedback: false`), then embed it inline under **Session stats & optimisations** without a `height` attribute:

```html
<agent-embed src="file:///<artifact-dir>/handoff-stats.html"></agent-embed>
```

Headless CLI or automation fallbacks (`--quiet` emits compact plain text without `=== SCRIPT REPORT ===`; `--json` emits compact JSON):

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --conversation-id <conversation-id> --quiet
python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --transcript <path-to-transcript.jsonl> --json
```

When `--conversation-id` is used without `--brain-dir`, the script checks `~/.gemini/antigravity/brain` first and falls back to `~/.gemini/antigravity-cli/brain` if the conversation folder is only present there.

## Why never read raw transcripts directly

Never open `transcript.jsonl` with `read_file` during `handoff`. Raw transcripts often add 25K–100K tokens into chat context right at close-out, crowding out verification and potentially pushing the thread past its cache or compaction cliff.

`session_stats.py` streams the JSONL locally using the Python standard library only, refuses symlinks and path traversal, echoes zero prompt or file contents, and prints ~100–200 tokens in `--quiet` text mode or emits a compact ~350–450-token inline HTML widget under `--html`.

## Audience split (`user_actions` vs `agent_diagnostics`)

`session_stats.py` separates recommendations by who can act on them:

- **`user_actions`:** Only actions the human user performs in the host UI (for example, running
  `/compact` or starting a fresh conversation when peak context reaches `>=150K`). `--html`
  renders **only** `user_actions` under **Action needed** (or the insufficient-data note when
  `turns == 0` or `total_in == 0`), and omits the bottom callout completely on valid runs below
  `150K`.
- **`agent_diagnostics`:** Internal workflow and CLI-hygiene signals (mid-thread model switches past
  `50K`, mid-turn KV cache drops, low parallel batching, un-delegated file reads, truncated CLI
  outputs, repeated non-scratch `write_file` rewrites, and high command failure rates). These stay
  out of the user's `--html` widget and are surfaced in `--json` / `--quiet` for the agent to fix
  in scope or offer as a plain-English confirmation prompt during Step 9.

## Metrics and optimisation signals

- **Model & KV cache health:** Flags mid-thread model switches past `50K` context (which invalidate most of the KV cache) and mid-turn KV cache drops where active tool or model turns lose cached context without an intervening `USER_INPUT` break (human breaks between prompts are ignored). Delegate cross-tier work to a subagent or fresh thread instead of switching models mid-thread.
- **Parallel tool batching:** Tracks average tools per tool-using turn and consecutive single-tool streaks. Batch independent file reads, searches, and shell checks in the same turn.
- **Delegation & context ceiling:** Plots context trajectory in the HTML widget with a `75K` visual amber threshold and `150K` ceiling line, firing `agent_diagnostics` at `100K` peak context (or `>=8` file reads with `0` subagents) and a `user_actions` compaction prompt at the `150K` ceiling. Route wide searches or multi-file sweeps to lightweight worker subagents, and reserve the strongest reasoning tier for deep architecture, security, or multi-file bug analysis.
- **Targeted edits & lean output:** Counts `brain/` scratch (`--body-file`) and `ArtifactMetadata` writes separately (`scratch_artifact_writes`) and exempts them from `repo_write_rewrites`, flagging only `>=3` and `>2x edit_file` repeated or `Overwrite` non-scratch `write_file` rewrites. Counts `GENERIC` tool outputs truncated for length (excluding `read_file` partial reads and quoted text), gated at `>=5` or (`>=3` and `>=10%` of tool calls) with a fixed public CLI allowlist (`KNOWN_CLIS`). Filters out sandbox-first probe denials, `gh pr checks` pending exit `8`, and normal exit `1` from `diff`/`grep`/`rg` from `failed_steps` (rate-gated at `>=3` and `>=15%` of commands).
- **Clean-run brevity:** In `--html`, valid sessions with empty `user_actions` omit the bottom `Action needed` block so the widget stays a compact 2-band visual card; Step 8/9 reports likewise omit empty sections and summarise landed work in 1–2 lines.
- **Subagent roll-up:** When run with `--conversation-id` (or a standard brain transcript path), sums resolved subagent turns and token counts alongside the main thread. Unreadable sibling subagent logs (such as sandbox `PermissionError` denials) are skipped gracefully and noted in the subagent count rather than failing the report.
- **Compaction order:** Run `handoff` (including `handoff_check.py` and `session_stats.py`) **first**, then `/compact` **second**, so decisions, tasks, and metrics are captured before context compresses.

## Turning `agent_diagnostics` into offered fixes

When `session_stats.py` flags `agent_diagnostics`, map each signal to a durable fix and either apply in-scope improvements or offer protected edits in a plain-English prompt during **Step 9** (re-running Step 7 verification if approved and applied):

- **`cmd:gh` / `cmd:git` / `cmd:ps` / `read_file` truncations:** Tighten the responsible skill, runbook, or helper command to pass `gh ... --json <fields> --jq`, `git diff --stat`, `ps`/`grep | cut -c 1-200`, or line-ranged `read_file` (`StartLine`/`EndLine`).
- **Non-scratch `write_file` rewrites (`repo_write_rewrites`):** Switch future edits to `edit_file` (or extract a small generator/template helper if full rewrites are unavoidable).
- **Un-delegated file-read sweeps (`>=8` reads, `0` subagents):** Update the relevant skill or workflow note to route multi-file discovery through a lightweight worker subagent.
- **Mid-turn KV cache drops or mid-thread model switch:** Keep active tool loops continuous, avoid switching endpoints mid-thread, and delegate cross-tier work to a subagent or fresh thread.
- **`>=150K` context ceiling:** Surface `user_actions` so the user runs `/compact` (or starts a fresh thread) immediately after close-out, and split oversized steps into subagent tasks.
