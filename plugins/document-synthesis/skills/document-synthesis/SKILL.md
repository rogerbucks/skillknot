---
name: document-synthesis
description: Use when the user wants to process, distil, compare, or synthesise a large set of generic documents (notes, PDFs, emails, CSVs, or reference folders) into grounded themes, decisions, entity maps, or knowledge-graph proposals without losing citations or blowing context budgets. Routes private Tier 1 batches strictly to local tools and uses chunked map-reduce with deterministic citation checks and low-trust preview landing.
license: MPL-2.0
compatibility: Works in any agent harness with Python 3.9+ for deterministic preflight, checkpointing, and verification. Includes an optional Antigravity run_workflow adapter in references/antigravity.md and reads optional personal overlays from ~/.config/skillknot/document-synthesis.md.
---

# document-synthesis: privacy-gated batch synthesis with verified citations

**The failure this prevents:** dumping dozens or hundreds of raw files into one long conversation.
Context fills up, attention drifts, citations get invented, one bad file aborts the run, and the
result stays trapped in chat history or floods a workspace with unreviewed cards.

Read optional personal overlays first if they exist:

- `~/.config/skillknot/document-synthesis.md` for default vault paths, intake commands, target
  collections, and local inference endpoint settings

If running inside Antigravity, also read [references/antigravity.md](references/antigravity.md) and
[references/models.md](references/models.md) before launching AI stages so the run uses native
budgeted fan-out (`run_workflow`) and the cheapest effective model tier at each step.

## Core design rules

1. **Deterministic first, AI second.** Use `scripts/doc_synth.py` (Python standard library only,
   zero network calls) for privacy screening, deduplication, span indexing, wave checkpointing,
   citation checking, and report rendering. Spend model tokens only on reading and synthesis.
2. **Privacy boundary is hard.** Classify the batch **before** any cloud model sees a file:
   - **Tier 1 (private / confidential):** Any folder or document holding personal IDs, health or
     legal records, credentials, or marked `private`, `secret`, `confidential`, `restricted`, or
     `tier1`. Run strictly with local scripts and a local OpenAI-compatible model endpoint. If the
     local endpoint is unavailable, stop and report **BLOCKED** — never fall back to cloud.
   - **Tier 2 (cloud-safe research / general):** Non-confidential documents, public reports,
     general notes, and reference libraries. Eligible for cloud map-reduce workers.
3. **Preview lands as a low-trust source.** A synthesis run produces one durable, searchable
   synthesis artifact stamped `trust_status: "not checked"` (`source_kind: "ai_synthesis"`) that
   cites the exact raw source IDs and spans it rests on. It stays at low trust as a reference
   source until a person actively references, edits, or confirms specific findings into ongoing
   work — preventing canvas clutter while keeping every run findable.
4. **Honest, not agreeable.** Every synthesis reports confidence (`high`, `medium`, `low`), shows
   contradictions and counter-evidence alongside supporting claims, and lists skipped or
   unextracted files (`pending_ocr`) explicitly so nothing disappears silently.

## Six-stage pipeline

| Stage | Engine | Job | Output |
| --- | --- | --- | --- |
| **0 Privacy gate** | Deterministic script | Fail closed on Tier 1 markers or hidden Unicode | Cleared file list or hard stop |
| **1 Intake & preflight** | Vault intake + `doc_synth.py preflight` | Deduplicate, extract text, assign stable span IDs | `manifest.json` |
| **2 Wave checkpoint** | `doc_synth.py wave` | Slice unprocessed docs into bounded resumable waves | Wave packets + `checkpoint.jsonl` |
| **3 Map extraction** | Fast/cheap parallel tier | Per-doc claims, entities, questions, exact `span_id`s | Verified JSONL records |
| **4 Reduce synthesis** | Strong synthesis tier | Cross-doc themes, tensions, links, gaps (JSON only) | `synthesis.json` |
| **5 Verify & land** | `doc_synth.py verify` + `render` | Check every `source_id`/`span_id`; emit low-trust source | `synthesis-preview.md` + `proposal-bundle.json` |

## Step-by-step procedure

### Step 1: Pick the synthesis lens and scope

Confirm the input directory (or existing reference store), the privacy tier (`research` vs.
`local-private`), and the synthesis lens from [references/lenses.md](references/lenses.md):

- `digest` (default) — themes, key claims, agreements, contradictions, open questions
- `decision` — options, evidence for and against each, risks, missing facts
- `entity-map` — people, organisations, dates, obligations, and relationships
- `audit` — gaps, inconsistencies, outdated statements, and items requiring verification
- `custom` — user-supplied question or schema goal

### Step 2: Run deterministic preflight (zero tokens)

If the user's workspace already has a batch intake CLI (for example, a local knowledge studio's
inbox intake), run that single-pass batch intake first so originals are stored immutably and the
full-text index rebuilds once. Then run `preflight`:

```sh
python3 scripts/doc_synth.py preflight \
  --input /path/to/documents \
  --out-dir /path/to/run-dir \
  --lens digest \
  --wave-size 12 \
  --max-doc-chars 24000
```

Inspect the manifest summary before spending tokens:

- If `blocked_privacy > 0` or `blocked_hidden_chars > 0`, stop immediately and show the flagged
  files to the user. Never auto-clean or bypass a block.
- Note any `pending_ocr` files (such as scanned PDFs with no embedded text layer) so the user can
  either run local OCR first or accept them as listed gaps in the synthesis.

### Step 3: Map in resumable waves (cheap tier)

Pull one wave at a time with `doc_synth.py wave --out-dir <run-dir>`, run one isolated cheap-tier
worker per document packet using the extraction schema in [references/lenses.md](references/lenses.md),
and commit each completed wave via `doc_synth.py record --out-dir <run-dir> --input <wave-out.json>`.

- **Escalate selectively, not globally:** only re-run an individual document on a mid-tier model if
  the cheap worker reports `needs_escalation: true` (dense legal/technical tables, ambiguous dates,
  or conflicting clauses).
- **Never dump raw files into the coordinator context:** keep raw text inside the isolated per-doc
  workers and pass only compact structured JSON forward.

### Step 4: Reduce across documents (strong tier)

Once all waves are checkpointed, pass **only** the verified JSON records from `checkpoint.jsonl`
(plus manifest metadata and `pending_ocr` counts) to one strong-tier synthesis pass using the
reduce schema in [references/lenses.md](references/lenses.md).

- Require every theme, claim, tension, and proposed connector to cite at least one `(source_id,
  span_id)` pair from the map records.
- For large sets (over ~80 mapped documents), run a two-level hierarchical reduce: first cluster
  and reduce groups of 25–40 map records into intermediate cluster briefs, then run one final
  cross-cluster synthesis pass.

### Step 5: Verify citations and render the low-trust preview source

Run deterministic verification and rendering:

```sh
python3 scripts/doc_synth.py verify \
  --out-dir /path/to/run-dir \
  --synthesis /path/to/run-dir/synthesis.json

python3 scripts/doc_synth.py render \
  --out-dir /path/to/run-dir \
  --topic workspace-main
```

- Any claim whose `source_id` or `span_id` does not exist in `manifest.json` is automatically
  moved to an **Ungrounded / Needs Check** section instead of being linked as verified evidence.
- `render` outputs:
  1. `synthesis-preview.md` — a standalone, scannable Markdown source document with frontmatter
     (`trust_status: not checked`, `source_kind: ai_synthesis`, `derived_from: [...]`, `run_id`).
  2. `proposal-bundle.json` — structured notes, connectors, open questions, and `cites` relations
     ready for optional graph promotion.

### Step 6: Land as a low-trust source (and expand only when wanted)

- **Default (`apply=false`):** Save `synthesis-preview.md` into the user's reference library as a
  **low-trust source (`trust_status: "not checked"`)** linked to its raw `derived_from` sources. It
  is immediately searchable and citable, while remaining clearly marked low trust until a person
  references, reviews, or confirms individual findings into ongoing notes, decisions, or plans.
- **Optional graph expansion (`apply=true`):** When the user explicitly asks to populate canvas
  cards and connectors from the verified bundle, import `proposal-bundle.json` with every record
  and `cites` link stamped `trust_status: "not checked"` and tagged with `run_id` so the whole
  batch stays reviewable and reversible.

## Validation

- Confirm `preflight` ran before any model call and reported zero unapproved Tier 1 or hidden-char
  blocks.
- Confirm every AI extraction landed in `checkpoint.jsonl` before the reduce stage ran.
- Confirm `verify` passed with every published citation resolved against `manifest.json`.
- Confirm the landed synthesis artifact is stamped `trust_status: "not checked"` and lists any
  `pending_ocr` or skipped files openly.

Adapters and references: [Antigravity adapter](references/antigravity.md),
[Model routing](references/models.md), [Synthesis lenses](references/lenses.md),
[Sources](references/sources.md).
