---
name: document-synthesis
description: Use when asked to process, distil, compare, or synthesise multiple documents, notes, PDFs, or folders into cited themes, decisions, or entity maps.
license: MPL-2.0
compatibility: Python 3.9+ for deterministic preflight, checkpointing, and verification. Includes an optional Antigravity adapter in references/antigravity.md and reads ~/.config/skillknot/document-synthesis.md.
---

# document-synthesis: privacy-gated batch synthesis with verified citations

Keep large batches out of one context window so citations stay grounded, bad files do not abort
runs, and outputs land cleanly.

Execution: on Tier 2 (`research`) batches only, when your host supports subagents, delegate
per-document map waves to fast isolated worker subagents so raw document text stays out of the
main conversation. Tier 1 (`local-private`) packets go only to the local loopback endpoint — never
send Tier 1 content to a subagent that runs in the cloud.

Read `~/.config/skillknot/document-synthesis.md` if present. In Antigravity, also read
[references/antigravity.md](references/antigravity.md) and [references/models.md](references/models.md).

## Core rules

1. **Deterministic first:** Run `scripts/doc_synth.py` (Python stdlib only, zero network) for
   privacy checks, dedup, span indexing, wave checkpoints, citation checks, and rendering.
2. **Hard privacy boundary:** Classify **before** any cloud model reads a file:
   - **Tier 1 (`local-private`):** Personal IDs, health/legal records, credentials, or
     `private`/`secret`/`confidential`/`restricted`/`tier1` markers. Use local scripts and a loopback
     local endpoint only; if unreachable, stop and report **BLOCKED**.
   - **Tier 2 (`research`):** Non-confidential docs, reports, notes, and reference folders.
3. **Low-trust landing:** Outputs land stamped `trust_status: "not checked"`
   (`source_kind: "ai_synthesis"`) citing `(source_id, span_id)` pairs until reviewed by a person.
4. **Honest output:** Report confidence (`high`/`medium`/`low`), counter-evidence, and `pending_ocr`
   or skipped files openly.

## Six-stage pipeline

| Stage | Engine | Job | Output |
| --- | --- | --- | --- |
| **0 Privacy gate** | `doc_synth.py` | Block Tier 1 markers or hidden Unicode | Cleared list or stop |
| **1 Preflight** | Intake + `preflight` | Deduplicate, extract text, index spans | `manifest.json` |
| **2 Wave slice** | `wave` | Pull next bounded doc packets | Wave packets + `checkpoint.jsonl` |
| **3 Map extract** | Isolated Tier 2 workers (loopback for Tier 1) | Per-doc claims, entities, questions, `span_id`s | Verified JSONL |
| **4 Reduce** | Strong synthesis pass (loopback only for Tier 1) | Cross-doc themes, tensions, links (JSON) | `synthesis.json` |
| **5 Verify & land** | `verify` + `render` | Validate citations; emit low-trust source | `synthesis-preview.md` + `proposal-bundle.json` |

## Procedure

1. **Scope & lens:** Confirm input folder (or vault), zone (`research` vs. `local-private`), and
   lens (`digest`, `decision`, `entity-map`, `audit`, or `custom`) from
   [references/lenses.md](references/lenses.md).
2. **Preflight (zero tokens):** Run any workspace inbox intake once, then:

   ```sh
   python3 scripts/doc_synth.py preflight --input <dir> --out-dir <run_dir> --zone research|local-private --lens digest
   ```

   Stop on `blocked_privacy > 0` or `blocked_hidden_chars > 0` (never bypass). Note `pending_ocr`
   files (local OCR or list as gaps).
3. **Map waves:** Never dump raw files or `wave --json` stdout into the coordinator context.
   Redirect wave packets to a file the coordinator **never reads**:
   - **Tier 2 (`research`):** Write
     `python3 scripts/doc_synth.py wave --out-dir <run_dir> --json > <wave_file>`, and have each
     isolated worker subagent read **only** its assigned document from `<wave_file>` per
     [references/lenses.md](references/lenses.md).
   - **Tier 1 (`local-private`):** Write
     `(umask 077; python3 scripts/doc_synth.py wave --out-dir <run_dir> --json > <local_wave_file>)`
     (`0o600`), read only by a local loopback script (never print to stdout or a cloud context; if
     no local-script route exists, stop and report **BLOCKED**).

   Commit with `doc_synth.py record --out-dir <run_dir> --input <wave_out.json>`, escalating only
   `needs_escalation: true`.
4. **Reduce:** Pass **only** `checkpoint.jsonl` records (plus manifest metadata and `pending_ocr`)
   to one synthesis pass citing `(source_id, span_id)` pairs; above ~80 docs use a two-level cluster
   reduce ([references/cli-and-stages.md](references/cli-and-stages.md)). For Tier 1
   (`local-private`), the reduce pass and any reading of `checkpoint.jsonl` or synthesis results
   must stay strictly on the local loopback model via a local script (never read into a cloud
   coordinator), or stop and report **BLOCKED**.
5. **Verify & render:** Run `doc_synth.py verify --out-dir <run_dir> --synthesis <run_dir>/synthesis.json`
   then `doc_synth.py render --out-dir <run_dir> --topic workspace-main`. Items with no valid
   citation move to `ungrounded` (**Ungrounded / Needs Check**); items with at least one valid span
   stay published with bad spans dropped and counted under `ungrounded_citations` — inspect both.
6. **Land (`apply=false` default):** Save `synthesis-preview.md` as a low-trust source
   (`trust_status: "not checked"`). Import `proposal-bundle.json` (`apply=true`) only if explicitly
   asked.

## Validation

- Confirm `preflight` cleared with zero Tier 1 or hidden-character blocks before AI calls.
- Confirm all waves landed in `checkpoint.jsonl`, `verify` passed against `manifest.json`, and
  `synthesis-preview.md` stays `trust_status: "not checked"` with gaps listed.

References: [CLI & stage schemas](references/cli-and-stages.md),
[Synthesis lenses](references/lenses.md), [Antigravity adapter](references/antigravity.md),
[Model routing](references/models.md), [Sources](references/sources.md).
