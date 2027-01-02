# Antigravity session stats & optimisation check

In Antigravity sessions, run the local `session_stats.py` helper during **Step 8 (Report honestly)** to add a compact token, tool-batching, and cache-health summary to the handoff report.

## Command

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --conversation-id <conversation-id> --quiet
```

Or pass an explicit log path directly:

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/session_stats.py" --transcript <path-to-transcript.jsonl> --quiet
```

## Why never read raw transcripts directly

Never open `transcript.jsonl` with `read_file` during `handoff`. Raw transcripts often add 25K–100K tokens into chat context right at close-out, crowding out verification and potentially pushing the thread past its cache or compaction cliff.

`session_stats.py` streams the JSONL locally using the Python standard library only, refuses symlinks and path traversal, echoes zero prompt or file contents, and prints ~100–250 tokens of stdout.

## Metrics and optimisation signals

- **Model & KV cache health:** Flags mid-thread model switches past `50K` context (which invalidate most of the KV cache) and cache drops after `>5m` idle pauses. Delegate cross-tier work to a subagent or fresh thread instead of switching models mid-thread.
- **Parallel tool batching:** Tracks average tools per tool-using turn and consecutive single-tool streaks. Batch independent file reads, searches, and shell checks in the same turn.
- **Delegation & context ceiling:** Checks peak context (`100K` warning, `150K` ceiling) and un-delegated file reads. Route wide searches or multi-file sweeps to lightweight worker subagents, and reserve the strongest reasoning tier for deep architecture, security, or multi-file bug analysis.
- **Targeted edits & lean output:** Flags heavy `write_file` rewrites over `edit_file`, truncated tool outputs (`--quiet`, `--json`, `head`/`tail`), and repeated non-zero command failures.
- **Subagent roll-up:** When run with `--conversation-id` (or a standard brain transcript path), sums resolved subagent turns and token counts alongside the main thread.
- **Compaction order:** Run `handoff` (including `session_stats.py`) **first**, then `/compact` **second**, so decisions, tasks, and metrics are captured before context compresses.
