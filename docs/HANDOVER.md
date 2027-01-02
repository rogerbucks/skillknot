# Handover

Where SkillKnot v2 stands, and how changes flow here. Follow [AGENTS.md](../AGENTS.md) throughout.
See [README.md](../README.md) for the overview and [INSTALL.md](INSTALL.md) for setup.

## What is live on `main`

**8 plugins, one skill each**, listed in [.claude-plugin/marketplace.json](../.claude-plugin/marketplace.json)
and [README.md](../README.md):

- `adversarial-review` — three-tier privacy-gated red-team reviewer with the Clean-Room Query Protocol
  ([references/clean-room-query.md](../plugins/adversarial-review/skills/adversarial-review/references/clean-room-query.md))
  and trusted-source freshness checks
- `apple-reminders` — fail-closed macOS Apple Reminders `EventKit` CLI (`reminders_ctl.py` +
  `eventkit_helper.swift`), compact stdio MCP server (`reminders_mcp.py`), and local list-policy
  overlay (`~/.config/skillknot/apple-reminders.md`)
- `document-synthesis` — privacy-gated, resumable multi-document synthesis with a deterministic
  helper script (`doc_synth.py`), citation checks, low-trust source landing, and an Antigravity
  `run_workflow` adapter
  ([references/antigravity.md](../plugins/document-synthesis/skills/document-synthesis/references/antigravity.md))
- `handoff` — sweeps decisions, findings, open questions, and next steps from chat to disk, syncs
  docs, verifies, and confirms before committing, pushing, or updating linked GitHub Projects
- `innovate` — Kill-a-Step, Reuse-First, and 3-lens reframe loop for non-trivial design problems
- `ownership-map` — corporate registry climbing, sister-asset mapping, and separating aligned
  interest from proven coordination
- `polish-document` — five-pass workflow for turning rough notes into structured documents
- `taxonomy-review` — folder, category, or tag balance review without moving files unasked

**Archived v1 history:** earlier v1 skills, hook plugins, and apps removed in v2 are preserved on
the `v1-claude-archive` Git tag.

## Scripts and workflows

- **Installer:** `scripts/install-antigravity.sh` copies standalone skills' `SKILL.md`,
  `references/`, and `scripts/` into `~/.gemini/config/skills/<name>/`,
  `plugins/*/antigravity/agents/` into `~/.gemini/config/agents/`, and full plugin bundles declaring
  `antigravity/plugin.json` into `~/.gemini/config/plugins/<name>/`. It replaces each folder whole,
  keeps a copy that differed under `~/.local/state/skillknot/backups/`, and never modifies
  `~/.config/skillknot/`.
- **Optional review gate:** `scripts/install_review_gate.py` adds a hook to Claude Code and
  Antigravity that stops the `adversarial-reviewer` without a preflight receipt. A person runs it;
  no plugin ships a hook.
- **Optional Claude Code updater:** `scripts/autoupdate.py` installs a macOS launchd job to keep
  `skillknot` plugins synced with `main`. `HOOK_PLUGINS` is currently empty because v2 ships no hook
  plugins.
- **Repository checks:**
  - `scripts/check.py` checks leaks, invisible characters, HTML comments inside `plugins/`,
    skill and agent format, relative Markdown links (`SKILL.md`, `docs/*.md`, and
    `plugins/**/references/*.md`), [reviewed-powers.json](../reviewed-powers.json) entries, and
    Git commit history. With `--history` it also fails a changed plugin whose version did not
    change, because an installed copy stays on its version.
  - `scripts/tidy.py` normalizes line endings, trailing whitespace, smart punctuation inside
    `plugins/**/*.md`, and JSON indentation.
  - `scripts/links.py` checks external web URLs on demand (not in CI, because many sites block
    automated requests and trigger false failures).
  - `scripts/session_setup.py` runs as a cloud `SessionStart` hook to configure the repository's
    noreply commit identity when appropriate.
- **GitHub Actions workflows:**
  - `ci.yml` runs `checks` (`unittest` and `check.py --history --require-terms` on repo PRs;
    `check.py` on forks) and `lint` (`tidy.py --check`, `markdownlint-cli2`, `ruff` check/format on
    `scripts` and `plugins`, `shellcheck`, `actionlint`, `zizmor`, `gitleaks`, and
    `agentskills validate`).
  - `review.yml` runs an automated reviewer merge gate posting one sticky comment (`PASS` is
    required; drafts fail immediately until marked ready; forks and Dependabot are skipped).
  - `auto-merge.yml` enables merge-commit auto-merge for non-draft PRs opened by the repository
    owner or Dependabot.

## How to ship a change here

- **One fresh branch per pull request, made from `main`.** Reusing a merged branch requires a force
  push; a new branch avoids that.
- **Run checks before pushing:** `python3 scripts/tidy.py`,
  `python3 scripts/check.py --history --require-terms`, `ruff` check/format on `scripts` and
  `plugins`, and `python3 -m unittest discover -s scripts`. The `.githooks/pre-push` hook runs
  `check.py` and `ruff`.
- **Record executable plugin capabilities:** any hook, script, agent, command, MCP server, or
  `allowed-tools` entry must be documented in [reviewed-powers.json](../reviewed-powers.json).
- **Mark the PR ready once checks pass.** Draft PRs fail the `review` check immediately; marking a
  PR ready triggers the actual automated review.

## Why it is built this way

- **One plugin per skill,** so a restricted machine can install only what it needs.
- **Fresh general text, never copies.** Each source is credited rather than copied verbatim.
- **Personal rules stay outside the repo,** in `~/.config/skillknot/<skill>.md`.
- **Vendor neutrality:** limits go in `compatibility`, and model names belong only in
  `references/models.md` (except a subagent's own `model:` frontmatter field).
- **CI only reads.** Formatting fixes run locally through `tidy.py`, so nothing pushes to `main`
  automatically.
- **Merge commits only.** Author names, emails, and commit messages are checked; committer names
  are skipped because GitHub writes the merging account's display name there.
- **CI checks out the pull request head commit,** so GitHub's temporary merge commit does not fail
  the identity check.

## Caveats

- **The leak check knows only the words on its list.** A clean run says nothing about unlisted
  terms.
- **External links are checked manually** via `python3 scripts/links.py`, which fails only on 404,
  410, or missing host errors.
- **Live runs still matter.** Whenever a skill changes, run a dry-run as a stranger would, because
  automated checks cannot judge whether advice is clear or accurate.

## Decisions that stay with the owner

- **Cutting releases.**
- **Rewriting public history,** which requires a force push.
- **Anything pushed to someone else's repo.**
