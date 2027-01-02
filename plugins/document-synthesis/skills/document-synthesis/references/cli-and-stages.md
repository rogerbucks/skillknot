# CLI Subcommands & Stage Schemas

Detailed CLI reference for `scripts/doc_synth.py` (Python standard library only, zero network calls)
and the JSON contracts passed between [SKILL.md](../SKILL.md) stages.

## 1. Subcommands & flags

In the commands below, `<skill_dir>` is the folder that holds this skill's `SKILL.md`.

### `preflight` — privacy gate, dedup, span indexing

```sh
python3 "<skill_dir>/scripts/doc_synth.py" preflight \
  --input <docs_or_vault_dir> \
  --out-dir <run_dir> \
  [--zone research|local-private] \
  [--lens digest|decision|entity-map|audit|custom] \
  [--topic <vault_topic>] \
  [--wave-size 12] \
  [--max-doc-chars 24000] \
  [--max-file-bytes <bytes>] \
  [--json | --quiet]
```

- Writes `<run_dir>/manifest.json` containing `ready_docs`, `pending_ocr`, `skipped`, `duplicates`,
  `blocked_privacy`, and `blocked_hidden_chars`.
- Exits non-zero (`2`) whenever `blocked_privacy > 0` or `blocked_hidden_chars > 0`. Stop
  immediately on non-zero exit — never auto-clean or bypass blocks.
- When pointed at an existing vault directory with `sources/` and `extracted/`, reads vault records
  and pre-built spans directly (`input_mode: "vault_sources"`).

### `wave` — pull next unprocessed packets

```sh
python3 "<skill_dir>/scripts/doc_synth.py" wave \
  --out-dir <run_dir> \
  [--limit <N>] \
  [--max-doc-chars <chars>] \
  [--json | --quiet]
```

- Selects up to `--limit` (default `wave_size` from `manifest.json`) documents not yet committed in
  `checkpoint.jsonl`.
- Returns `selected`, `already_done`, `total_ready`, `remaining_after`, and `docs[]` (each with
  `source_id`, `title`, `dense_hint`, and `formatted_text` annotated with `[span_id]` headers).

### `record` — validate & checkpoint wave output

```sh
python3 "<skill_dir>/scripts/doc_synth.py" record \
  --out-dir <run_dir> \
  --input <wave_out.json> \
  [--json | --quiet]
```

- Validates every mapped extraction against `manifest.json` (`source_id` and `span_id`), counts
  `invalid_spans`, and appends verified records to `<run_dir>/checkpoint.jsonl`.

### `verify` — check reduce citations

```sh
python3 "<skill_dir>/scripts/doc_synth.py" verify \
  --out-dir <run_dir> \
  --synthesis <run_dir>/synthesis.json \
  [--json | --quiet]
```

- Checks every `(source_id, span_id)` citation in `themes` and `tensions` against `manifest.json`.
- Moves a theme or tension into `ungrounded` (`Ungrounded claims (needs human check)`) **only when
  it has no valid citation**; an item with at least one valid span alongside bad ones stays
  published, with bad spans dropped into `dropped_citations` and counted under
  `stats.ungrounded_citations`. Always inspect both `ungrounded` and `ungrounded_citations`.

### `render` — emit low-trust source & proposal bundle

```sh
python3 "<skill_dir>/scripts/doc_synth.py" render \
  --out-dir <run_dir> \
  [--topic workspace-main] \
  [--json | --quiet]
```

- Emits `<run_dir>/synthesis-preview.md` (frontmatter: `trust_status: not checked`,
  `source_kind: ai_synthesis`, `derived_from: [...]`, `run_id`) and `<run_dir>/proposal-bundle.json`
  (`landing_mode: "low_trust_source_first"` with `optional_graph_expansion` holding `notes`,
  `connectors`, and `cites`).

## 2. Escalation & large-batch reduce rules

- **Selective escalation:** Re-run only individual documents where the worker returns
  `needs_escalation: true` (dense legal/technical tables, ambiguous dates, or internal
  contradictions) on a stronger worker pass, never the whole wave.
- **Hierarchical reduce (>80 docs):** When `checkpoint.jsonl` exceeds ~80 records, cluster into
  groups of 25–40 map records, reduce each cluster into an intermediate brief, then run one final
  cross-cluster synthesis pass producing `synthesis.json`.
- **Low-trust landing (`apply=false` vs `apply=true`):** By default (`apply=false`), land only
  `synthesis-preview.md` as a searchable low-trust source. Import `proposal-bundle.json` records and
  `cites` links (`apply=true`) only when the user explicitly requests graph expansion; every
  imported item retains `trust_status: "not checked"` and `run_id`.
