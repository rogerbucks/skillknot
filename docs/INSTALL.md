# Install notes

SkillKnot v2 ships 8 vendor-neutral skills, each packaged as its own plugin. See the
[README](../README.md) for the list and [AGENTS.md](../AGENTS.md) for repository rules. Earlier v1
skills, apps, and hook plugins are preserved on the `v1-claude-archive` Git tag.

## 1. Install into Antigravity

From a clone of this repo, run:

```sh
./scripts/install-antigravity.sh
```

The script copies standalone skills under `plugins/*/skills/*` (`SKILL.md`, `references/`, and
`scripts/`) into `~/.gemini/config/skills/<name>/`, the `adversarial-reviewer` agent into
`~/.gemini/config/agents/`, and plugins declaring `antigravity/plugin.json` (such as
`apple-reminders`) into `~/.gemini/config/plugins/<name>/`. Run it again after a pull to update.
Each folder is replaced whole, and a copy that differed is kept under
`~/.local/state/skillknot/backups/`. Nothing under `~/.config/skillknot/` is modified.

## 2. Install into Claude Code

Add the marketplace:

```bash
claude plugin marketplace add rogerbucks/skillknot
```

Install only the plugins you want:

```bash
claude plugin install adversarial-review@skillknot
claude plugin install apple-reminders@skillknot
claude plugin install document-synthesis@skillknot
claude plugin install handoff@skillknot
claude plugin install innovate@skillknot
claude plugin install ownership-map@skillknot
claude plugin install polish-document@skillknot
claude plugin install taxonomy-review@skillknot
```

Run a skill as `/<name>:<name>`, or let the agent pick it from its description.

**For another agent,** copy `plugins/<name>/skills/<name>/` into that agent's skills folder.

## 3. Add your personal overlay (optional)

Each skill reads `~/.config/skillknot/<skill>.md` if it exists. Keep personal folders, names, voice
samples, and house rules there, outside this public repo.

| Skill | Useful things to put in its overlay |
| --- | --- |
| `adversarial-review` | An `approved-providers: name, name` line for who may see non-public material, house standards, risk appetite, or extra lenses (also reads `~/.config/skillknot/voice.md` for comms voice samples and banned phrases) |
| `apple-reminders` | YAML frontmatter (`default_list`, `cloud_lists`, `private_lists`, `aliases`) enforced in code by the CLI and MCP server, plus Markdown routing notes below |
| `document-synthesis` | Default vault paths, intake commands, and target locations |
| `handoff` | Where decisions, tasks, and notes live, and any repo or project conventions |
| `innovate` | Personal constraints or defaults |
| `ownership-map` | Where maps are filed and preferred conventions |
| `polish-document` | House style and required frontmatter |
| `taxonomy-review` | What counts as a top-level group and naming rules |

## 4. Turn on the review gate (optional)

`adversarial-review` asks the agent to run its privacy check before a cloud review. This hook makes
sure of it: the `adversarial-reviewer` cannot start without a recent receipt that matches the files.

```sh
python3 scripts/install_review_gate.py
```

It adds one hook to Claude Code's `~/.claude/settings.json` and Antigravity's
`~/.gemini/config/hooks.json`, and backs up each file first. Add `--tool claude` or
`--tool antigravity` for one of them, or `--uninstall` to turn it off. It guards against a skipped
step. It cannot stop an agent that uses a different subagent, and both tools carry on if the hook
command itself cannot start.

## 5. Keep Claude Code plugins current (optional, macOS)

From a clone of this repo, run once:

```bash
python3 scripts/autoupdate.py --install-launchd
```

It adds a background job that runs at login and every 15 minutes. Each run asks GitHub for the
newest commit on `main` and stops if nothing changed. When `main` has moved, it refreshes the
`skillknot` marketplace, updates your installed `skillknot` plugins, and installs any `skillknot`
plugin you do not have yet, leaving other marketplaces and plugins untouched. Restart Claude Code
to pick up updates.

No SkillKnot v2 plugins currently ship hooks (`HOOK_PLUGINS` in `scripts/autoupdate.py` is empty).
If a plugin with hooks is added later, it is held back from automatic install and update so you can
review and update it manually.

The job runs its own copy of the script from `~/.local/share/skillknot`, so a later push never
changes what runs on your Mac until you run the install command again. The log is
`~/.local/state/skillknot/autoupdate.log`. Run `python3 scripts/autoupdate.py --force` to update
now, or `python3 scripts/autoupdate.py --uninstall-launchd` to stop it. Plugins stay installed.

## 6. Local checks and contributing

Follow [AGENTS.md](../AGENTS.md). Turn on the local Git hooks with:

```sh
git config core.hooksPath .githooks
```

Keep your private word list at `~/.config/skillknot/blocked-terms.md`, one word per bullet. Before
pushing a change, run:

```sh
python3 scripts/tidy.py
python3 scripts/check.py --history
python3 scripts/links.py
python3 -m unittest discover -s scripts -p "test_*.py"
```

Add `--require-terms` to `scripts/check.py` when your local word list is present (CI supplies the
word list for repository PRs). Anything that lets a plugin act (hooks, scripts, agents, commands,
MCP servers, or `allowed-tools`) must be recorded in [reviewed-powers.json](../reviewed-powers.json).
