# Research board app

A single-file Claude artifact that runs the research whiteboard standard as a working app, instead of a canvas that has to be hand-built and hand-checked.

## The principle

**The data is the source of truth. A picture is a view of it.**

A research board fails in three ways: facts drift between pages, guesses get presented as official, and the upkeep (links, counts, layout, review) eats the time meant for research. So:

1. **Structured data, not a canvas.** Items, relationships, questions, sources, plan rows and reviews are records. Counts, as-of lines and navigation are computed, so they cannot go stale.
2. **Trust labels are enforced, not requested.** Everything starts `not checked`. Only a human Confirm click, stamped with the date, makes anything `official`. Editing an official item drops it back.
3. **Research is a capped loop.** Orange questions (max 12) go to search, come back as findings, get confirmed at the owner's source, and raise new questions. Nothing a model returns skips the human check.
4. **Right model for the cost of being wrong.** Sweeps on the default tier. Verification and review on the complex tier. The quick tier is not used for research.
5. **A gate before sharing.** Blocking checks: no unchecked High-impact items, complete official records, fresh as-of date, queue cap, no order-implying labels, no broken relationships, a review newer than the last change.
6. **Adversarial review with tests.** A reviewer that has not seen the work must give a falsifiable test per finding. No test means it is labelled opinion.
7. **Private by default.** Data stays in the artifact database. Sharing is a separate, deliberate act: Copy report leaves out Plan, Rules and Review. Anything that must not leave does not go in the app.

## Views

Overview, Map, Master data, Research, Ask Claude, Review, .Plan, .Rules, How it works.

## Claude features

- **Run search**: one question, web search, JSON finding with sources.
- **Verify**: checks an item against the owner's source. You confirm.
- **Complete a research pass**: runs the open queue, saves items as not checked, accepts answers, adds raised questions within the cap. Two rounds at most.
- **Ask Claude**: chat with tools to read the board and add questions, items, relationships and plan rows. It cannot mark anything official.

## Limits

- Search finds pages. It cannot open a link you give it, so you confirm the owner's page yourself.
- Uses the viewer's own Claude limits.
- Single user. No per-page access control.

## Run it

Build with `python3 build.py` (see DEVELOPING.md), then publish `app/index.html` as a Claude artifact with capabilities `{"db": {}, "sample": {"webSearch": true}, "user": {"scopes": ["profile"]}}`.

## Origin

Derived from the research whiteboard standard (v2026-12-20.3). The whiteboard plumbing (claims, `ifVersion`, 50-op limits, top bars, page links, visual overflow checks) is gone. The rules that carry trust (labels, gate, loop, review) are kept and enforced.
