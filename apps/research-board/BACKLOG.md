# Research board app: backlog

the owner's to-do list. Done rows are removed. Last updated 20 December 2026, standard v2026-12-20.6. Workstreams: see the bottom of this file.

| Priority | Action | Why it matters | Status |
| --- | --- | --- | --- |
| High | Private by default: each person's workspaces live in their own private storage, invisible to everyone else (the owner included). Only what they explicitly share (a workspace, published pages, a page, container, element or linked artifact) goes to a shared area. Migrate the existing data. | Today every workspace sits in shared storage, so anyone the app is shared with can see all of it | Open (stream P, first: ahead of any more multi-user work) |
| High | Live test topic: fix the review findings (unconfirmed versions stated as fact, no sources, no as-of dates, empty scope) | First full adversarial review found them; the gate is failing | Open (test data only) |
| Medium | Multi-user: share the app with a colleague and test editing together (presence, names on notes and comments) | Built and tested with a simulated second person only | Open, needs the owner to share |
| Medium | Browser back and forward move through the app: views, pages, containers and the selected element | Simple navigation people already know | Open (stream A) |
| Medium | Place navigation and info windows to suit the screen: side panels in landscape, bottom sheets in portrait | Dialogs and the side bar cover the work on phones and tablets | Open (stream B) |
| Medium | Tree view always visible for location awareness (workspaces, pages, containers), minimisable, and auto-minimised when the screen is too small | You always know where you are | Open (stream B; the side bar is the first cut) |
| Medium | Snap magnets when moving or resizing: align left, right, centre, top, bottom and edges, and match spacing, when close by. Hold Ctrl (or Cmd) to place freely | Keeps boards neat without manual nudging | Open (stream D) |
| Medium | Inline editing on the board: the box grows while you edit so there is room to type, then goes back to the size you had set | Edit in place instead of in a dialog | Open (stream D) |
| Medium | Double-click a box edge to fit the box to its content | Quick tidy of one box without dragging | Open (stream D) |
| Medium | Live check in Chrome of this release: groups in groups, spatial view, mentions, rule fix, side bar, live artifact embeds | Built and tested against a mock runtime; embeds only run inside Claude | Open (stream C) |
| Low | Browser test for the one-click rule fix | The fix runs after a Claude check, which the mock does not return yet | Open (stream C) |

## Workstreams (can run in parallel)

| Stream | Scope | Files it owns | Runs with |
| --- | --- | --- | --- |
| P. Private storage | Move each person's data to private storage, add explicit sharing, migrate existing data. Limit to know: inside one app, sharing is by app role, not per named person. For named people: a separate instance of the same app per sharing need. Claude creates it and copies the shared content; the owner clicks Share to name people (no tool can set sharing); content syncs through a live embed of the instance. Needs a short spike first: can an embedded instance save what it is sent, and can the app create the instance itself rather than Claude | `02-state`, `04-derived` (save helpers), start-up data wiring in `90-shell`, a new `33-sharing` | B, C. Goes before A (both touch `90-shell`) and before the two-person test |
| A. Routing | Back and forward through views, pages, containers, selection | `90-shell`, `26-navigator` (open helpers) | B, C; after P |
| B. Navigation layout | Always-on tree, auto-minimise, orientation-aware side bar and dialogs | `32-sidebar`, `03-dialogs`, `styles.css` | A, C |
| D. Box editing and sizing | Snap magnets (Ctrl to override), resizable boxes, inline editing that grows then restores the size, double-click an edge to fit content | `20-board`, `22-minimap-tidy`, `30-spatial` | P, A, B, C |
| C. Live check and test data | Chrome check of this release, rule-fix test, live test topic findings | `tests/`, app data only | A, B |
| the owner | Share the app for a two-person test (after P); delete the old account skill | none | any time |
