---
name: polish-document
description: Use when asked to review, tidy, professionalise, reformat, or restructure rough notes or drafts into a clear, structured Markdown document.
license: MPL-2.0
compatibility: Works with any agent that can read and write Markdown files. Diagrams use Mermaid, which needs a renderer that supports it.
---

# polish-document: a rough capture becomes a professional document

**Formatting alone is the lowest-value pass.** Fix structure before prose, prose before Markdown,
and Markdown before diagrams.

Privacy & execution: classify files by path and topic **before** any cloud model reads them.
**Private** files (credentials/keys, personal IDs, health/family/financial/local-legal records, or
`private`/`secret`/`confidential`/`restricted` paths) must never enter a cloud thread or cloud
subagent — process them only via a host-configured local loopback endpoint/script, or stop and
report **BLOCKED** if no local route exists. For **non-private or public** files only, read the
whole cleared source before proposing anything (never polish from an excerpt) and delegate
multi-file consistency checks or large formatting sweeps to isolated worker subagents.

Read project rules first, then `~/.config/skillknot/polish-document.md` if present. Never polish
from an excerpt — read the whole cleared file first.

| Pass | Question | Output |
| --- | --- | --- |
| **1 Gaps** | What is missing? | Ranked list of missing sections |
| **2 Review** | What reads unfinished? | Fixes + short list to raise |
| **3 Format** | Standard Markdown? | Rewritten structured document |
| **4 Diagrams** | Where does prose struggle? | Mermaid in doc (table/ASCII in chat) |
| **5 Hand off** | Too long or multi-audience? | Split recommendation |

## Pass 1: gaps (first)

Before formatting hides rough edges, check what a competent version needs (decision rights,
rollback, stop condition) and trace asserted cascade links. Name each gap in one line: **what is
missing and what breaks without it**.

**Never insert invented content into the author's prose.** Put proposed additions at the end so the
author promotes them:

```markdown
> [!note]- Proposed additions, not yet adopted
>
> Gaps found on <date>. Promote any that earn their place, and delete the rest.
```

## Pass 2: review

- **Fix silently:** typos, fragments, empty bullets, duplicates, mixed markers/tabs/indents, bold
  lines used as headings, person drift.
- **Raise, do not fix:** date-only titles (propose subject title), risky or secondary figures (mark
  **unverified**, never delete), and buried decisions/actions (move to decision records or tasks).

## Pass 3: standard Markdown

One `#` title, `##` sections, `###` subsections (never bold headings); `-` bullets, numbers only for
true order; blank lines around headings, tables, lists, and code blocks; convert parallel lists into
tables; bold only key phrases; keep prose tight.

## Pass 4: diagrams

Use plain Mermaid (no colour classes; nest at most one deep) only where structure carries meaning; in
chat without Mermaid, use tables or ASCII:

| Shape | Diagram |
| --- | --- |
| Cascade / layers | `flowchart TD` (dotted feedback edge) |
| Plan-do-check-decide loop | `flowchart LR` with decision node |
| Lifecycle + stop condition | `flowchart TD` (dotted failure path) |
| Two weighed options | One diagram each, side by side |

## Pass 5: hand off & file output

- Flag docs past ~10 sections or serving multiple audiences for splitting.
- **Never overwrite the original unasked** (back up first if asked). Write a new file, mark the
  original superseded with a forward link, and ask which copy to retire.

## Report

Bottom line first: **ranked gaps**, **one-sentence fix summary**, **decisions needed** (title, two
copies, pass-2 flags), and a **link to the new file**.

Sources: [references/sources.md](references/sources.md).
