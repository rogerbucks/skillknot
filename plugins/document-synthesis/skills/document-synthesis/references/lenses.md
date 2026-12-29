# Built-in synthesis lenses

Pick the lens that matches what the user wants to learn from the document set. Every lens uses the
same verified `(source_id, span_id)` citation contract and surfaces counter-evidence alongside
supporting claims.

| Lens | Best for | Map focus | Reduce emphasis |
| --- | --- | --- | --- |
| `digest` (default) | General folders, mixed notes, background reading | Core claims, key facts, recurring entities, open questions | Cross-cutting themes, agreements, contradictions, gaps |
| `decision` | Proposals, quotes, options papers, trade-off memos | Options mentioned, pros/cons, costs, constraints, risks | Side-by-side trade-offs, strongest case for and against, missing facts |
| `entity-map` | Contracts, correspondence, project archives | People, organisations, assets, dates, obligations, dependencies | Who/what connects to whom, timelines, conflicting obligations |
| `audit` | Policies, runbooks, mixed drafts, compliance packs | Normative rules, dates/versions, unsupported numbers, ambiguities | Inconsistencies across docs, stale claims, unverified figures |
| `custom` | Any specific user question | Facts and quotes directly answering or refuting the question | Direct answer, counter-evidence, confidence, what is still unknown |

## Extraction discipline (Map stage)

Every per-document map record must include:

- `source_id` — exact ID from `manifest.json`
- `title` — concise human-readable title
- `summary` — 2–3 plain sentences describing what the document actually says
- `claims` — list of atomic statements, each with:
  - `statement` — one clear, plain-English assertion
  - `confidence` — `high` (explicitly stated), `medium` (strongly implied), or `low` (tentative)
  - `span_id` — exact span ID from the input packet (never invented)
  - `quote` — short verbatim excerpt (160 characters or fewer) from that span
- `entities` — key people, organisations, systems, or topics named
- `open_questions` — ambiguities, missing dates, or unresolved references inside the document
- `needs_escalation` — boolean (`true` only when a stronger model is needed to untangle dense
  tables, legal phrasing, or internal contradictions)

## Synthesis discipline (Reduce stage)

Every cross-document synthesis record must include:

- `title` — plain subject title (never just a date)
- `executive_summary` — scannable 3–5 sentence overview
- `themes` — grouped insights with `confidence` and exact `(source_id, span_id)` citations
- `tensions` — explicit `case_for` and `case_against` entries wherever documents disagree or show
  trade-offs
- `open_questions` — gaps the document set does not answer
- `connectors` — proposed relationships (`supports`, `contradicts`, `extends`, `depends_on`)
  between themes, each with a concise `why`
