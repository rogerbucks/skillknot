---
name: research-board
description: Use when building or running a research board, whiteboard, canvas or dashboard that tracks findings, sources and open questions, or when a board keeps drifting, going stale or presenting guesses as fact. Keeps the records as the single source of truth, treats every picture as a generated view, and lets only a person's dated Confirm mark a finding official.
license: MPL-2.0
compatibility: Works with any agent and any store that keeps structured records (a database, files or a spreadsheet). Search steps need a web search tool. Drawing a view needs a tool for the chosen canvas or page format.
---

# research-board: the records are the truth, the board is a view

**A research board fails in three ways.** Facts drift between pages. Guesses get shown as
settled. Upkeep (links, counts, layout, rechecks) eats the time meant for research. This skill
fixes all three by splitting the work in two:

| Part | What it is | Who may change it |
| --- | --- | --- |
| **The records** | Items, relationships, questions, sources, plan rows and reviews, as structured data | The agent and the person, with every change dated |
| **The views** | Any whiteboard, canvas, map, report or page drawn from the records | Nobody by hand. Regenerate it instead |

**Read the personal overlay at `~/.config/skillknot/research-board.md` if it exists.** It may
name the store, the view format, the question cap, and the sources that count as an owner's.

## Rule 1: edit records, never the picture

- **Every fact lives once,** as a record. A view only shows it
- **Compute what can drift:** counts, "as of" dates, navigation and cross-links. Never type them
- **A fix made on a view is lost.** Make it in the records, then redraw
- **If no view tool exists,** a plain report from the records is a valid view

## Rule 2: only a person makes anything official

Every item carries one trust label:

| Label | Meaning | How it gets there |
| --- | --- | --- |
| **Not checked** | The default for everything, including all agent output | Created |
| **Official** | A person checked it at the owner's source | The person's Confirm, stamped with the date |

- **The agent never sets Official,** however sure it is. It may only propose
- **Editing an Official item drops it back** to Not checked
- **Say which label a fact has** whenever a view or reply shows it

## Rule 3: research is a capped loop

1. **Questions wait in a queue,** seeded from the person's ask and agreed with them, and capped (12 is a sensible default) so the board stays focused
2. **Search answers one question at a time** and returns a finding with its sources
3. **Findings go in as Not checked,** and the question is marked answered
4. **New questions a finding raises** join the queue only while it is under the cap
5. **Stop after two rounds** (a round is one pass through the whole queue) and hand over for checking. Nothing an agent returns skips the
   person

## Rule 4: match the effort to the cost of being wrong

- **Broad sweeps** run on the agent's everyday setting
- **Checking a finding and reviewing the board** run on its most careful setting
- **The cheapest, fastest setting** is not used for research, because a wrong fact here is
  expensive and hard to see
- **"Setting" means model tier and effort.** If you have no tiers of your own, the
  `model-picker` skill in this repo maps them

## Rule 5: a gate before anything is shared

Block sharing until all of these pass:

- [ ] No unchecked high-impact item. The person sets impact, and **an unmarked item counts as
  high impact,** so a board nobody has rated cannot pass
- [ ] Every Official item has its source and date
- [ ] The "as of" date is fresh: within 30 days unless the overlay sets another window. Use a
  shorter one for fast-moving subjects such as laws or prices
- [ ] The question queue is within its cap
- [ ] No labels that imply an order or ranking the data does not support
- [ ] No relationship points at a missing item
- [ ] A review is newer than the last change (each review is a dated record of findings and
  their tests)

## Rule 6: review hostile, with tests

**A reviewer that has not seen the work reads the board.** Each finding must come with a test
someone could run to prove it wrong. A finding without a test is labelled opinion.

## Rule 7: private by default

- **Records stay in a private store.** Sharing is a separate, deliberate step
- **A shared copy leaves out** the plan, the rules and the reviews unless asked
- **Anything that must never leave** does not go in the records at all

## Known limits

- **Some search tools find pages but cannot open a link you give them.** Check yours. If it
  cannot, the person confirms the owner's page
- **One owner per board.** The rules above assume one person holds the Confirm

## The full standard

This skill is the short, portable principle. The full standard it comes from (page layout,
navigation, master data, review, publishing and the container model) lives in this repo at
[apps/research-board/standard/SKILL.md](../../../../apps/research-board/standard/SKILL.md),
next to a reference app built on it ([apps/research-board](../../../../apps/research-board/README.md)).
The reference app targets one vendor's artifact runtime; this skill does not depend on it.

Sources: [references/sources.md](references/sources.md).
