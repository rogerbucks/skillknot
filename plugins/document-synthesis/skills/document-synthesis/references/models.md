# Model routing by stage and harness

Use the cheapest model tier that reliably produces structured, citation-grounded output at each
stage. Deterministic scripts handle intake, deduplication, span indexing, checkpointing, citation
verification, and rendering at zero token cost.

| Stage | Antigravity (`run_workflow`) | Claude / general cloud harness | Tier 1 local-only (OpenAI-compatible) |
| --- | --- | --- | --- |
| **Preflight, chunking, verify, render** | `doc_synth.py` (no model) | `doc_synth.py` (no model) | `doc_synth.py` (no model) |
| **Map: routine docs** (notes, emails, CSVs, clean text) | `flash_lite` (Gemini Flash-Lite tier) | Haiku | Fast local instruct model (7B–14B) |
| **Map: dense docs or selective escalations** (long PDFs, tables, ambiguous terms) | `flash` (Gemini Flash tier) | Sonnet | Mid/large local instruct model (24B–32B+) |
| **Reduce: cross-doc synthesis & tensions** (runs once on compact JSON) | `pro` (Gemini Pro tier) | Opus (medium/high effort) | Strongest available local model |
| **Scanned PDFs / whiteboard OCR** | Local vision model first; cloud vision only for Tier 2 if approved | Local vision model first | Local vision model only (loopback/LAN) |

## Routing guardrails

- **Tier 1 never crosses to cloud:** If a batch contains private or confidential files, every AI
  stage stays on the right-most column (local OpenAI-compatible endpoint). If the local server is
  down, stop and report **BLOCKED**.
- **Single-turn map workers:** Embed the bounded text packet directly in each map worker's prompt
  so it needs zero tool calls. Multi-turn tool loops multiply cached prompt reads and inflate cost.
- **Escalate per document, never per batch:** Let the cheap tier flag `needs_escalation: true` on
  tricky documents instead of upgrading an entire 100-file run to a heavy model.
