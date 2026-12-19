# RAGSource — Decisions

Short log of engineering decisions. Add an entry before implementing anything that is hard to reverse. Major architectural decisions need student approval first.

## Template

```
### D-NNN: <title>
- Date / Status: YYYY-MM-DD / Proposed | Accepted | Superseded by D-NNN
- Context: what problem, which requirement (PROJECT_STATUS ID), what constraints
- Alternatives: options considered, one line each
- Decision and rationale: what was chosen and why
- Trade-offs: what is given up
- Consequences: what this changes, follow-up work, how it will be verified
```

## Recorded decisions

### D-001: Project name is RAGSource
- Date / Status: 2026-12-19 / Accepted
- Context: The assignment requires a separate repo whose name the student chooses (p.1).
- Decision and rationale: **RAGSource**, chosen by the student. Repository: `Boazalon/RAGSource`.
- Consequences: Used in the repo name and CLI banner/help.

### D-002: Public repository visibility (instructor exception)
- Date / Status: 2026-12-19 / Accepted (settled)
- Context: The written assignment says "private GitHub repository" (p.1). The student reports that the instructor approved a public repository.
- Decision and rationale: The repo stays public, based on the student's reported instructor approval. This is a settled decision; it is not revisited or re-confirmed unless the student raises it. The written assignment text still says private, and this record preserves that distinction.
- Trade-offs: Everything committed is public.
- Consequences: Never commit secrets or non-redistributable data; scan before each push. Mention the exception in the submission PDF.

### D-003: Assignment 2 decisions are not inherited
- Date / Status: 2026-12-19 / Accepted
- Context: Earlier lessons describe other projects' architectures (grep, semantic search, media pipelines, etc.).
- Decision and rationale: Process lessons (requirement tracking, TDD discipline, evidence, budget, secrets) apply. Technical choices are made fresh for this exercise.
- Consequences: Subject, embedding model, vector index, GraphRAG implementation, answering model, tokenizer and chunking remain **open** and need approval via a new decision entry each.

## Pending decisions (not yet made)

Subject and sources · embedding model (must fit 8 GB RAM, ~7.8 GB free disk) · vector index · GraphRAG implementation (LightRAG suggested, not required) · answering model and OpenRouter budget · tokenizer for the 2,000-token limit · TDD function and its behaviours · chunking and passage ID scheme · project layout and dependency tooling.
