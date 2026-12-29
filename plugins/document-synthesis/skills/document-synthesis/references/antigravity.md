# Antigravity adapter for document-synthesis

This adapter maps the vendor-neutral `document-synthesis` method onto Antigravity's native
orchestration primitives (`run_workflow`, `with_budget`, `parallel`, `phase`, `tokens_used`, and
MCP tools) to maximise accuracy, speed, and cost control on Tier 2 document batches.

> **Hard boundary:** Never run Antigravity cloud `run_workflow` agents on Tier 1 (`private/`)
> documents. For Tier 1 batches, run `scripts/doc_synth.py` locally and call a loopback/local
> OpenAI-compatible model endpoint only.

## Why this adapter uses `run_workflow`

| Problem in a normal chat | How the Antigravity adapter solves it |
| --- | --- |
| Reading 50+ files fills one context window | Each document is read by a tiny, single-use `agent()` inside `parallel()`, keeping the parent chat clean |
| Expensive flagship model reads boilerplate | Map workers run on `flash_lite` / `flash`; only flagged edge cases escalate; `pro` runs once on compact JSON |
| Free-form replies drop citations or drift | Every `agent()` passes a strict JSON `schema`, validated by the `finish` tool before returning |
| One bad document kills the whole batch | Work runs in small resumable waves (8–15 docs) persisted to `checkpoint.jsonl` after every wave |
| Runaway token spend on huge folders | Every wave and reduce pass runs inside `with_budget(max_tokens=..., max_agents=..., max_seconds=...)` |
| Dozens of slow MCP write calls | Deterministic `doc_synth.py` verifies citations and renders one low-trust synthesis source first |

## Cost and accuracy tuning rules

1. **Tier the models per stage** (see [models.md](models.md)):
   - Clean, straightforward docs (short notes, emails, CSVs): `model="flash_lite"`
   - Dense PDFs, long reports, or subtle clauses: `model="flash"`
   - Selective retry when a worker returns `needs_escalation: true`: `model="flash"` (or `model="pro"` for critical legal/technical ambiguity)
   - Cross-document synthesis reduce: `model="pro"` (receives only distilled JSON, never raw files)
2. **Size `max_tokens` for `total_tokens` (including cache reads):** In Antigravity `run_workflow`,
   `tokens_used()["total_tokens"]` includes `cache_read_tokens`. Keep per-doc workers single-turn
   (embed the bounded text chunk directly in the prompt so the worker needs zero tool calls!) —
   zero tool turns means zero repeated prefix cache reads and dramatically lower token cost.
3. **Keep wave sizes between 8 and 15 documents:** In `run_workflow`, if one agent inside
   `parallel()` fails, the remaining agents in that `parallel()` call are cancelled. Small waves +
   immediate `doc_synth.py record` checkpointing bound blast radius and let you resume cleanly.
4. **Hierarchical reduce above 60–80 documents:** If `checkpoint.jsonl` exceeds ~80 records or
   ~120k characters of JSON, add a middle `parallel()` cluster-reduce phase on `flash` (groups of
   25–30 records) before the single `pro` synthesis pass.
5. **Land as a low-trust source first:** Register `synthesis-preview.md` via your workspace's
   reference-capture tool (for example, `studio_capture_reference` with `refType="ai_synthesis"`
   and `tags=["synthesis", "low-trust", run_id]`) so it enters the reference library at
   `trust_status: "not checked"` and cites its `derived_from` source IDs. Only expand
   `proposal-bundle.json` into canvas notes/connectors (`studio_propose_note`,
   `studio_propose_connector`, `studio_cite_reference`) when the user explicitly requests `apply=true`.

## Ready-to-run `run_workflow` template

Before invoking `run_workflow`:

1. If using a local studio inbox, run its batch intake once so raw files live in `sources/`.
2. Run `python3 <skill_dir>/scripts/doc_synth.py preflight --input <dir> --out-dir <run_dir> --lens <lens>`
   and confirm zero privacy/hidden-char blocks.
3. Pass the script below to `run_workflow` (either via `Script` or saved to your scratch directory
   as `ScriptPath`) with `Args`:

```json
{
  "script_path": "<abs_path_to_doc_synth.py>",
  "out_dir": "<abs_path_to_run_dir>",
  "lens": "digest",
  "custom_goal": "",
  "topic": "workspace-main",
  "wave_size": 10,
  "map_model": "flash_lite",
  "escalate_model": "flash",
  "reduce_model": "pro",
  "max_tokens": 600000,
  "max_seconds": 900
}
```

```python
import json
import re
import subprocess
from pathlib import Path

DOC_SYNTH = args["script_path"]
OUT_DIR = args["out_dir"]
LENS = args.get("lens", "digest")
CUSTOM_GOAL = args.get("custom_goal", "")
TOPIC = args.get("topic", "workspace-main")
WAVE_SIZE = int(args.get("wave_size", 10))
MAP_MODEL = args.get("map_model", "flash_lite")
ESCALATE_MODEL = args.get("escalate_model", "flash")
REDUCE_MODEL = args.get("reduce_model", "pro")
MAX_TOKENS = int(args.get("max_tokens", 600_000))
MAX_SECONDS = int(args.get("max_seconds", 900))


def run_helper(*cli_args):
    proc = subprocess.run(
        ["python3", DOC_SYNTH, *cli_args],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


MAP_SCHEMA = {
    "type": "object",
    "required": [
        "source_id",
        "title",
        "summary",
        "claims",
        "entities",
        "open_questions",
        "needs_escalation",
    ],
    "properties": {
        "source_id": {"type": "string"},
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["statement", "confidence", "span_id", "quote"],
                "properties": {
                    "statement": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "span_id": {"type": "string"},
                    "quote": {"type": "string"},
                },
            },
        },
        "entities": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "needs_escalation": {"type": "boolean"},
        "escalation_reason": {"type": "string"},
    },
}

REDUCE_SCHEMA = {
    "type": "object",
    "required": [
        "title",
        "executive_summary",
        "themes",
        "tensions",
        "open_questions",
        "connectors",
    ],
    "properties": {
        "title": {"type": "string"},
        "executive_summary": {"type": "string"},
        "themes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "summary", "confidence", "citations"],
                "properties": {
                    "name": {"type": "string"},
                    "summary": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "citations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["source_id", "span_id"],
                            "properties": {
                                "source_id": {"type": "string"},
                                "span_id": {"type": "string"},
                                "quote": {"type": "string"},
                            },
                        },
                    },
                },
            },
        },
        "tensions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["topic", "case_for", "case_against", "citations"],
                "properties": {
                    "topic": {"type": "string"},
                    "case_for": {"type": "string"},
                    "case_against": {"type": "string"},
                    "citations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["source_id", "span_id"],
                            "properties": {
                                "source_id": {"type": "string"},
                                "span_id": {"type": "string"},
                            },
                        },
                    },
                },
            },
        },
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "connectors": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["from_theme", "to_theme", "label", "why"],
                "properties": {
                    "from_theme": {"type": "string"},
                    "to_theme": {"type": "string"},
                    "label": {"type": "string"},
                    "why": {"type": "string"},
                },
            },
        },
    },
}


def map_prompt(doc):
    goal_line = f"Custom goal: {CUSTOM_GOAL}\n" if CUSTOM_GOAL else ""
    return (
        f"Extract structured findings for source_id={doc['source_id']} ({doc['title']}).\n"
        f"Lens: {LENS}\n{goal_line}"
        "Rules:\n"
        "- Do NOT call any file or shell tools; all text is provided below.\n"
        "- Cite ONLY exact span_id labels shown in [span_id] headers below.\n"
        "- Quote short verbatim phrases (<= 160 chars) supporting each claim.\n"
        "- Set needs_escalation=true only if the text is dense, ambiguous, or contradictory.\n"
        "- Return JSON via finish immediately.\n\n"
        f"{doc['formatted_text']}"
    )


async def run_all(scope):
    phase("Map waves")
    existing_waves = [
        int(m.group(1))
        for p in Path(OUT_DIR).glob("wave-*.json")
        if (m := re.fullmatch(r"wave-(\d+)\.json", p.name))
    ]
    wave_num = max(existing_waves, default=0)
    while True:
        wave = run_helper(
            "wave", "--out-dir", OUT_DIR, "--limit", str(WAVE_SIZE), "--json"
        )
        docs = wave["docs"]
        if not docs:
            break
        wave_num += 1
        log(
            f"Wave {wave_num}: mapping {len(docs)} doc(s) ({wave['remaining_after']} left after)"
        )
        mapped = await parallel(
            docs,
            lambda d: agent(
                map_prompt(d),
                schema=MAP_SCHEMA,
                role=f"Map {d['source_id']}",
                model=ESCALATE_MODEL if d.get("dense_hint") else MAP_MODEL,
            ),
        )
        # Selective escalation for flagged documents only
        flagged = [
            (idx, docs[idx])
            for idx, item in enumerate(mapped)
            if item.get("needs_escalation") and not docs[idx].get("dense_hint")
        ]
        if flagged:
            log(
                f"Wave {wave_num}: escalating {len(flagged)} flagged doc(s) to {ESCALATE_MODEL}"
            )
            upgraded = await parallel(
                flagged,
                lambda pair: agent(
                    map_prompt(pair[1]),
                    schema=MAP_SCHEMA,
                    role=f"Escalate {pair[1]['source_id']}",
                    model=ESCALATE_MODEL,
                ),
            )
            for (idx, _), rec in zip(flagged, upgraded):
                rec["needs_escalation"] = False
                mapped[idx] = rec

        wave_out = Path(OUT_DIR) / f"wave-{wave_num:04d}.json"
        wave_out.write_text(json.dumps(mapped, indent=2) + "\n", encoding="utf-8")
        rec_res = run_helper(
            "record", "--out-dir", OUT_DIR, "--input", str(wave_out), "--json"
        )
        log(
            f"Wave {wave_num} saved: {rec_res['recorded']} recorded, {rec_res['invalid_spans']} bad spans flagged"
        )

    phase("Reduce synthesis")
    ckpt_path = Path(OUT_DIR) / "checkpoint.jsonl"
    records = [
        json.loads(line)
        for line in ckpt_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    manifest = json.loads((Path(OUT_DIR) / "manifest.json").read_text(encoding="utf-8"))
    reduce_input = {
        "lens": LENS,
        "custom_goal": CUSTOM_GOAL,
        "doc_count": len(records),
        "pending_ocr": manifest.get("pending_ocr", []),
        "extractions": records,
    }
    synthesis = await agent(
        "Synthesise these verified per-document extractions in plain, scannable English.\n"
        "Rules:\n"
        "- Do NOT call any file or shell tools; use only the JSON below.\n"
        "- Ground every theme and tension with exact (source_id, span_id) pairs from extractions.\n"
        "- Present both sides of any disagreement or trade-off under tensions.\n"
        "- Return JSON via finish.\n\n" + json.dumps(reduce_input, indent=2),
        schema=REDUCE_SCHEMA,
        role=f"Synthesise ({LENS})",
        model=REDUCE_MODEL,
    )
    synth_path = Path(OUT_DIR) / "synthesis.json"
    synth_path.write_text(json.dumps(synthesis, indent=2) + "\n", encoding="utf-8")

    phase("Verify & render low-trust source")
    verify_res = run_helper(
        "verify", "--out-dir", OUT_DIR, "--synthesis", str(synth_path), "--json"
    )
    render_res = run_helper("render", "--out-dir", OUT_DIR, "--topic", TOPIC, "--json")
    usage = tokens_used(scope)
    return {
        "verify": verify_res,
        "render": render_res,
        "tokens": usage,
    }


try:
    result = await with_budget(
        run_all,
        max_tokens=MAX_TOKENS,
        max_agents=200,
        max_seconds=MAX_SECONDS,
    )
    print(json.dumps(result, indent=2))
except BudgetExceeded as err:
    log(
        "Stopped cleanly at budget cap; completed waves remain saved in checkpoint.jsonl:",
        err,
    )
    print(json.dumps({"status": "budget_paused", "detail": str(err)}))
```

## After `run_workflow` finishes

1. Inspect `verify` counts (`verified_citations`, `ungrounded_citations`, `pending_ocr_count`) and
   token spend.
2. Land `synthesis-preview.md` into the user's workspace reference store as a **low-trust source**
   (`trust_status: "not checked"`), citing its raw `derived_from` sources.
3. Present a concise summary to the user with links to `synthesis-preview.md` and note that it
   stays at low trust until referenced or confirmed into ongoing work.
