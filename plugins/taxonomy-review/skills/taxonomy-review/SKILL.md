---
name: taxonomy-review
description: Use when asked to review folder, category, or tag structure, spot split or merge candidates, or decide where items belong without moving files unasked.
license: MPL-2.0
compatibility: Works with any agent that can list and read the files or records being organised. Needs no scripts.
---

# taxonomy-review: recommend merges and splits, never move a file unasked

Privacy & execution: classify paths and topics **before** any cloud model reads a file or
listing. **Private** trees (credentials/keys, personal IDs, health/family/financial/local-legal
files, or `private`/`secret`/`confidential`/`restricted` paths) must never enter a cloud thread or
cloud subagent — use a host-configured local loopback route only, or stop and report **BLOCKED**
if no local route exists. For **non-private or public** trees only, delegate folder counting and
tag-inventory scans to fast isolated research subagents so large listings stay out of the main
conversation.

Read project rules first, then `~/.config/skillknot/taxonomy-review.md` if present. A **group**
(e.g. a folder) is the single home an item lives in; a **tag** is a label, and an item may hold
many.

## 1. Measure

Count items per group and record **size** (smallest and largest first), **name overlap**,
**shared tags** across groups, and **tag clusters** inside large groups.

## 2. Read the signals honestly

| Signal | Means | Confidence |
| --- | --- | --- |
| Merge candidate with **shared tags** | Related content | Reasonable |
| Merge candidate with **name overlap only** | Names look alike | **Weak, and say so** |
| Merge candidate with **neither** | A person must read it | None |
| Split candidate **with tag clusters** | Clusters mark split lines | Reasonable |
| Split candidate with **no tags** | Large, nothing to split on | None |

Never present name-overlap matches as content matches. If few items are tagged, state plainly that
recommendations rest on size and names alone.

## 3. Propose

Give one numbered list with groups, proposed move/merge/split, evidence, and confidence. **Batch
proposals into one approval** rather than asking per item.

## 4. Apply only after approval

1. **Move items and preserve tags** untouched.
2. **Update incoming links** matching old paths in the same pass (search first).
3. **Refuse on destination name clashes** — ask whether to merge or keep separate; never silently
   rename.
4. **Confirm group creation or removal** explicitly every time.

## Do not

Create a group just because a tag names one, mirror group names in a sibling tag hierarchy, rename
to avoid clashes, or treat scheduled proposals as approved.

Sources: [references/sources.md](references/sources.md).
