# Where this design comes from

These files were written fresh for SkillKnot from general map-reduce document engineering practices
and local-first knowledge-graph workflows. No text was copied from private setups or from the
sources below.

- **[Agent Skills specification](https://agentskills.io/specification).** Skill folder structure,
  frontmatter fields, and progressive disclosure layout.
- **[CommonMark](https://commonmark.org/).** Standard Markdown formatting for rendered synthesis
  previews.
- **Map-reduce and provenance engineering.** Separating deterministic preflight, resumable wave
  checkpointing, and post-synthesis citation verification from LLM reasoning keeps large document
  runs reproducible, auditable, and bounded in cost.
- **Low-trust synthesis landing.** Treating AI synthesis output as a low-trust (`not checked`)
  source until a person references or confirms findings into ongoing work prevents unreviewed AI
  cards from polluting a knowledge graph while keeping every synthesis searchable.
