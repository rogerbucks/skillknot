---
name: ownership-map
description: Use when asked who owns or controls a company, what sister assets or conflicts exist, or whether entities are connected beyond registered owners.
license: MPL-2.0
compatibility: Needs web search. Works with any agent. Drawing the map needs a diagram surface; otherwise falls back to Mermaid or a table.
---

# ownership-map: who actually benefits, and from what?

Registered owners rarely show who has power. Trace the **ultimate controller**, their **sister
assets**, and the **gap between stated purpose and where capital actually goes**.

Privacy & execution: classify inputs by path and topic **before** any cloud model reads them.
**Private** inputs (credentials/keys, personal IDs, health/family/financial/local-legal files, or
`private`/`secret`/`confidential`/`restricted` paths) must never enter a cloud thread or cloud
subagent — use a host-configured local loopback route only, or stop and report **BLOCKED** if no
local route exists. For **public or non-private** sources only, delegate parallel filing lookups
and corporate-tree searches to fast isolated research subagents so raw filings stay out of the
main conversation.

Read project rules first, then `~/.config/skillknot/ownership-map.md` if present.

## Five passes, in order

Stop each pass once the question is answered.

### 1. Climb to ultimate control

Follow control to **a person, family trust, state fund, or genuinely spread public register** and
name which one you reached. Check dual-class shares, voting caps, trusts, and shareholder
agreements; name the exact instrument (not just a surname), and note any **>15% minority stake**
moving towards control.

### 2. Fan out to sister assets

List **every material asset** under that controller, especially cross-sector holdings: **private
vehicles**, **>5% minority stakes** (marked minority), and **exits within two years** (marked
historic).

### 3. Stated purpose against behaviour

| Column | Source | Test |
| --- | --- | --- |
| **Stated purpose** | Annual report, investor day, chair's letter | Quote/paraphrase closely; do not editorialise |
| **Behavioural motive** | Where revenue and capital go | What would this entity fight hardest to protect? |
| **The tell** | One observable, citable fact | Would a sceptic accept it as evidence? |

Every behavioural claim needs **a tell** (revenue share, capital spend, transaction, or public stance
against self-interest); otherwise label it opinion or drop it.

### 4. Constraints

Record **live regulatory action** (investigations, courts, inquiries), **funded competitors**, and
**gaps where law stops short**.

### 5. Where interests align

**Alignment is not collusion.** Name the shared mechanism (revenue exposure, lobbying, regulation);
never claim coordination without documented proof, and note where the parties compete.

## Output

- **Three or more entities: draw it** (tables flatten containment). Company is the box; controller is
  inside it (or group by controller when asked who holds what). Put values side by side only for the
  same measure; stack distinct facts.
- Model unlike owners separately (offer an "others" roll-up only as an option). Colour by one
  question at a time; parent takes the strongest child exposure.
- Fallback: top-down Mermaid chain (edges labelled with `%` and instrument), or table/ASCII in chat.
- Tag claim groups **`confident`**, **`fairly sure`**, or **`guessing`**; mark secondary/trade-press
  figures **unverified**.

## Boundaries & speed

- Never assert collusion without proof, infer editorial control from ownership alone, treat
  estimates as audited, or map private individuals outside corporate roles.
- Batch **6–10 parallel searches**; read opening two pages and segment revenue tables rather than
  full annual reports.

Sources: [references/sources.md](references/sources.md).
