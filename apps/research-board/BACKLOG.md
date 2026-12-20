# Research board app: backlog

the owner's to-do list. Done rows are removed. Last updated 20 December 2026, standard v2026-12-20.6. Workstreams: see the bottom of this file.

| Priority | Action | Why it matters | Status |
| --- | --- | --- | --- |
| High | Private by default: live check inside Claude. Built: each person's workspaces live in their own private storage; the Share button shares a whole workspace or chosen pages, containers, elements, notes and linked artifacts with everyone who can open the app; named sharing goes through a shared copy of the app. The owner moves the old shared data with one click (banner) | Built and tested against a mock runtime only; private storage and embeds only run inside Claude | Open (stream P, built; needs the live check) |
| High | Live test topic: fix the review findings (unconfirmed versions stated as fact, no sources, no as-of dates, empty scope) | First full adversarial review found them; the gate is failing | Open (test data only) |
| Medium | Multi-user: share the app with a colleague and test editing together (presence, names on notes and comments) | Built and tested with a simulated second person only | Open, needs the owner to share |
| Medium | Browser back and forward: live check inside Claude. Built: the address records the view, topic, page and selected element | Tested in a plain browser; inside Claude the frame may keep its own history | Open (stream A, built; needs the live check) |
| Medium | Export to other documents and integrations, including shared Apple Notes. Plan: see "Export and integrations (stream E)" below | Get research out to where people already work | Partly done: Markdown, HTML and CSV files, share sheet and copy. Next: local Apple Notes server, connectors (stream E) |
| Medium | Split and merge workspaces: live check inside Claude. Built: Split or merge button, preview, crossing-relationship choices, duplicate flags (dupOf plus a .Plan row) and Undo | Built and tested against a mock runtime only | Open (stream F, built; needs the live check) |
| Medium | Workspace data sources: connect Obsidian vaults, web pages and third-party apps as the foundation of a research workspace, with saved views, search filters and sub-folders choosing what comes in. Imported records keep a link to where they came from and start as not checked | A workspace should start from what the owner already has, not a blank page | Open (stream G) |
| Medium | Live check in Chrome of this release: groups in groups, spatial view, mentions, rule fix, side bar, live artifact embeds | Built and tested against a mock runtime; embeds only run inside Claude | Open (stream C) |
| Low | Browser test for the one-click rule fix | The fix runs after a Claude check, which the mock does not return yet | Open (stream C) |

## Data model layers (stream O)

Agreed by the owner on 2026-12-20. Records, trust labels and views are solid. The gaps are in the middle layers.

| Layer | Today | Gap |
| --- | --- | --- |
| Identity | id and ref (D1, F2, T3) | No aliases or external ids as fields |
| Kinds and fields | Three fixed kinds, same fields for all | Kinds are code, not data; no per-kind required fields |
| Vocabulary | Term kind with name, code, note | No definition or synonyms, so duplicates under other names go unseen |
| Taxonomy | "contains" and "is part of" verbs | "Is a kind of" and "is part of" are mixed; no category tree |
| Ontology | Seven fixed verbs | No definitions, inverses, or limits on which kinds a verb joins; "maps to" has no strength |
| Provenance | Official, my link, not checked; Sources list | A source is not tied to the claim it backs; no record of who made it (person, Claude, sub-agent) |
| Time | asOf and a version string | No change history or valid dates |
| AI layer | get_standard tool | No data dictionary for Claude; no fixed test questions |

Decisions: kinds are editable per topic, starting with document, framework and term. "Maps to" takes one of the five SKOS strengths: exact, close, broader, narrower, related.

Outputs (a page, a summary, a report, an export) become records. Each knows who it is for, what it was built from, the feedback it got, and why it says what it says:

- Audiences: an audience profile per topic picks kinds, fields, detail, preferred names and tone, and says whether it can be published. Facts never fork; only the lens changes.
- Feedback: a reviewer panel per topic. Feedback is a record on a fact or output (agree, disagree, unclear, missing, wrong), tied to the version it was given against. Disagreement flags a fact as disputed. Feedback never makes anything official; only the owner's Confirm does.
- Rationale: a "why" field on relationships, status changes and audience choices, and decision records (question, options, arguments for and against, choice, effects) for larger choices. Claude gives a why for anything it adds.
- Update only what changed: every record has a version that goes up on each edit. Each output stores the facts and versions it was built from. A change marks only dependent outputs stale, and Rebuild runs only on those.

Build order:

1. Kinds and verbs as data (definitions, inverses, allowed kinds), with today's lists as defaults
2. Definition and synonyms on every item, used by search and duplicate checks
3. Mapping strength on "maps to", shown on the arrow
4. Claim-level sources and who made each claim
5. A get_model tool for Claude, plus 5 to 10 test questions per topic in the tests
6. Built-from tracking and stale badges
7. Rationale fields, then decision records
8. Audience profiles and audience-aware summaries
9. Reviewer panel and feedback (needs P's sharing)
10. Later: change history, valid dates, JSON-LD export with SKOS and PROV terms

Standard: section 4 gains the registry, definitions, mapping strength and claim sources, and a rule check flags a verb used between kinds it does not allow.

### Research items (stream O)

Both need deep research before they are built. A first-pass design is in place so the research can test it.

**Note types and how to set them up.** The app has most types already, but in separate places. Proposal: one shared set of types (like the W3C Web Annotation "motivation"), a lifecycle for each, and one-click promote from one type to the next.

| Type | Purpose | Lifetime | Today | Next |
| --- | --- | --- | --- | --- |
| Ephemeral note | Quick capture | Days: process or drop | Board notes | Nudge after 7 days: promote to item, question, term or action, or archive |
| Working comment | Ongoing thoughts on an element | Until resolved | Comments | Open and resolved state |
| Review comment | Finding against a version | Until addressed | Review findings | Tie to version and reviewer |
| Question | Research to do | Until answered | Research queue | Already a loop |
| Action item | Work with an owner | Until done | .Plan | Owner and due date |
| Decision | Why a choice was made | Permanent | None | Decision records |
| Core output | Published, per audience | Versioned | Pages, Copy report | Output records |

**Defined terms system.** A glossary of key terms for standards, frameworks and processes that every research run uses. Options: terms per workspace (today; they drift), one app-wide glossary (one meaning cannot fit every context), a core glossary with workspace overrides, or concept-based entries (ISO 704 and ISO 1087). Proposal: a core glossary built the concept way. Each concept has a preferred name, synonyms, and definitions credited to their source (owner, version, clause) with trust labels. A workspace inherits the core, adds its own terms, and overrides by choosing which definition it prefers, never by copying text. Claude reads the glossary before research, links terms in findings, and proposes new terms as not checked. The core glossary is private unless shared.

## Export and integrations (stream E)

What an artifact can and cannot do:

- Apple Notes has no web API, so nothing can write into a shared note directly from a web page.
- Route 1, no setup: the device's share sheet (iPhone, iPad, Mac). Notes is offered there, including "add to an existing note", which works for shared notes. Needs a spike: the app runs inside Claude's frame, which may block the share sheet.
- Route 2, always works: download a file (Markdown, HTML, Word, CSV) with the downloads capability, then open or drop it into Notes. Also "Copy as rich text" for pasting, if the frame allows the clipboard.
- Route 3, Claude desktop app only: a local Apple Notes MCP server on the Mac, which the app calls through the mcp capability (`host:` server). The owner would install one; the app shows the option only where it is found.
- Other integrations through the viewer's own connectors (mcp capability, each needs consent): Google Docs or Drive, Microsoft 365, Fastmail notes, and Slack. Claude Docs: link out, or export Markdown to import.

What gets exported: a page, a container, a selection, or the public snapshot (Copy report already leaves out .Plan, .Rules and Review). Exports follow stream P's sharing rules, so private items never leave by export.

Build order once planned: spike the share sheet and clipboard in the live frame, then downloads (Markdown, HTML), then the share sheet, then connectors. Files: a new `34-export` module, plus export buttons on pages and containers.

## Workstreams (can run in parallel)

| Stream | Scope | Files it owns | Runs with |
| --- | --- | --- | --- |
| P. Private storage | Built: private store per person, Share dialog, one-click move of old data, shared copy for named people. Findings: the app cannot create the copy itself (pages have no tool that makes artifacts), so Claude creates it from the request the Share dialog copies; the copy saves what it is sent only when its own owner sends it. Inside one app, sharing is by app role, not per named person | `02-state`, `04-derived` (save helpers), start-up data wiring in `90-shell`, a new `33-sharing` | B, C. Goes before A (both touch `90-shell`) and before the two-person test |
| A. Routing | Back and forward through views, pages, containers, selection | `90-shell`, `26-navigator` (open helpers) | B, C; after P |
| B. Navigation layout | Done: always-on tree, auto-minimise, orientation-aware side bar and dialogs. Next: follow-ups from the live check | `32-sidebar`, `03-dialogs`, `styles.css` | A, C |
| D. Box editing and sizing | Done: snap magnets, resizable boxes, fit to content, inline editing, container fit, the modifier keys with Undo toasts, table, list, Kanban and page-block editing. Rules as built: spec/05-board.md and spec/06-pages-and-containers.md. Follow-up: a size field for keyboard-only resizing (the one WCAG 2.5.7 exception left) | `20-board`, `22-minimap-tidy`, `23-groups`, `30-spatial`, view bodies in `21` and `25`, a new `37-box-edit` | P, A, B, C |
| O. Data model layers | Plan in the stream O section: kinds and verbs as data, vocabulary, mapping strength, claim sources, model for Claude, built-from tracking, rationale, audiences, feedback. Work that does not touch saving can start now; the rest waits for P | `01-standard-data`, `12-view-data`, relationship form in `11-view-overview`, tools in `18-view-claude` and `20-board`, a new `36-model`; saving in `02-state` after P | B, C, D; after P for storage |
| E. Export and integrations | Share sheet, downloads, local Apple Notes server, connectors (plan above) | new `34-export`, buttons in `21-pages-containers` | All. Exports respect P's sharing rules, so the final step follows P |
| F. Split and merge workspaces | Built: move or combine workspace data with a preview and Undo | storage helpers from P, a new `35-workspaces` | After P |
| G. Workspace data sources | Source connectors (Obsidian vault folder or saved search, web page or feed, third-party apps through the viewer's connectors), filters and sub-folder choice, scheduled or on-demand refresh, import as not checked. Links: uses stream O's source and provenance model (each imported claim tied to its source record), and shares connector plumbing with stream E (one connector layer for import and export). Private by default under stream P | new `38-sources`, O's source records, E's connector layer | After O's source model |
| C. Live check and test data | Chrome check of this release, rule-fix test, live test topic findings | `tests/`, app data only | A, B |
| the owner | Share the app for a two-person test (after P); delete the old account skill | none | any time |
