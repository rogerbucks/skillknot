# Roadmap Sequencing Principles

Apply these principles whenever creating, reviewing, or re-sequencing a multi-stage or
cross-repo roadmap.

## 1. Build pipeline & unblock first

Land CI, review gates, flaky merge-blocking tests, and build/review tooling before stacking heavy
feature work on top. Every merge-blocking flake or broken gate multiplies cost across every PR
that follows it.

## 2. Data trust, privacy & security gates first

- Pull read-only privacy and security reviews forward into the **preceding release cycle** so
  findings resolve before implementation begins.
- Land privacy boundaries, access controls, provenance tracking, and data isolation **before**
  external integrations, automations, or broad data queries.

## 3. Speed & quality floors early

Front-load automated cross-platform checks, performance regression gates, and release-blocking
faults ahead of new feature work so regressions are caught immediately rather than compounded.

## 4. Dependency-driven & parallel-safe lanes

- Order foundations (shared schemas, properties, build pipelines) strictly ahead of consumers.
- Separate independent items cleanly so each can run in its own isolated branch/worktree and
  separate thread without merge or schema collisions.

## 5. User value & daily pace

Deliver highest daily leverage early, keep unfinished work behind flags or clean defaults, and keep
each ship small enough to reach verification and release on schedule.

## 6. Surface ambiguities instead of guessing

When priority trade-offs, ownership, or scope boundaries are unclear, stop and present concrete
re-sequencing options rather than silently guessing.

## Mandatory adversarial review before locking a sequence

Before writing or updating the canonical GitHub sequence issue, run an independent read-only
**adversarial review** of the proposed sequence and plan (using an installed `adversarial-review`
skill if available, otherwise an independent read-only critique pass). Explicitly check for:

1. **Dependency inversions** — consumers scheduled ahead of the foundations they rely on.
2. **Privacy or security boundary gaps** — external integrations, automations, or data queries
   scheduled before isolation, access, or consent layers.
3. **Build-pipeline bottlenecks** — flaky tests, review gates, or missing speed/platform guards
   deferred behind heavy feature work.
4. **Parallel-lane conflicts** — two concurrent items modifying the same module, schema, or
   worktree.
5. **Unflagged ambiguities** — unresolved priority or trade-off decisions that should be put to the
   user first.
