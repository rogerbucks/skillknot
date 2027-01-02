# Antigravity session stats & optimisation check

In Antigravity sessions, run the local `session_stats.py` helper during **Step 8 (Report honestly)** to render a compact visual token, tool-batching, context-trajectory, and cache-health summary for the handoff report.

## Command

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

## Metrics and optimisation signals

- **Model & KV cache health:** Flags mid-thread model switches past `50K` context (which invalidate most of the KV cache) and cache drops after `>5m` idle pauses. Delegate cross-tier work to a subagent or fresh thread instead of switching models mid-thread.
- **Parallel tool batching:** Tracks average tools per tool-using turn and consecutive single-tool streaks. Batch independent file reads, searches, and shell checks in the same turn.
- **Delegation & context ceiling:** Plots context trajectory in the HTML widget with a `75K` visual amber threshold and `150K` ceiling line, while firing text optimisation recommendations at `100K` peak context (or `>=8` file reads with `0` subagents) and at the `150K` ceiling. Route wide searches or multi-file sweeps to lightweight worker subagents, and reserve the strongest reasoning tier for deep architecture, security, or multi-file bug analysis.
- **Targeted edits & lean output:** Flags heavy `write_file` rewrites over `edit_file`, truncated tool outputs (`--quiet`, `--json`, `head`/`tail`), and repeated non-zero command failures.
- **Subagent roll-up:** When run with `--conversation-id` (or a standard brain transcript path), sums resolved subagent turns and token counts alongside the main thread. Unreadable sibling subagent logs (such as sandbox `PermissionError` denials) are skipped gracefully and noted in the subagent count rather than failing the report.
- **Compaction order:** Run `handoff` (including `session_stats.py`) **first**, then `/compact` **second**, so decisions, tasks, and metrics are captured before context compresses.
