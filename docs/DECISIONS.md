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

### D-004: Subject and document sources
- Date / Status: 2026-12-19 / Accepted (subject by the student; sources by the student's instruction "no Wikipedia, verify every source's licence")
- Context: M1a-M1b. The repo is public (D-002), so every stored text must be redistributable. The syllabus reference, Alberts MBoC 7th ed. ch. 17, is copyrighted.
- Alternatives: (a) Alberts and NCBI Bookshelf books (MBoC 4th ed., Cooper's *The Cell*): copyrighted, free to read only; Bookshelf also blocks automated access with reCAPTCHA, so no licence could be verified. (b) OpenStax Biology 2e, LibreTexts pages under BY-NC / BY-NC-SA, PMC articles without a CC licence: non-commercial or unlicensed, excluded to keep redistribution simple. (c) Wikipedia: excluded by the student. (d) Chosen: LibreTexts pages whose page tag is CC BY or CC BY-SA, and PMC review articles with CC BY 4.0 (checked in the JATS XML and in Europe PMC isOpenAccess).
- Decision and rationale: Subject = the cell cycle and its biochemical regulation. Collection D01-D08: three open textbook pages (D01-D03) and five peer-reviewed open-access reviews (D04-D08) covering cyclin-CDK control, G1/S, p53-p21-RB, APC/C and the spindle checkpoint, DNA damage, and links to cancer. Mapping to Alberts ch. 17: cell-cycle control system (D01, D02, D05, D07), G1/S and DNA-damage arrest (D04, D05), APC/C and mitotic exit (D06, D07, D08), cancer (D03, D04, D08).
- Trade-offs: Documents are excerpts (first ~1,500 words, cut at a paragraph boundary, text only). Truncation drops later sections of the reviews. Share-alike (D01, D02) obliges attribution and the same licence for those texts. No Alberts text is used, only its topics.
- Consequences: `NOTICE.md` carries attribution. Collection hash `data/manifest.json` must be recorded at comparison time (M1e). D01-D03 licence versions and author names come from the source pages, which should be checked before any redistribution outside coursework. Evaluation questions (M1c) are not written yet.

### D-005: Evaluation data design (questions, expected answers, development set)
- Date / Status: 2026-12-19 / Accepted by the student with corrections: multi-document questions must truly need several documents (EQ3, EQ4 rewritten), and the second absent question must be non-clinical (EQ8 replaced)
- Context: M1c-M1e. The assignment asks for eight questions in four categories and expected answers kept out of indexes and prompts. The wording of "unclear or conflicting" and "absent" is open to interpretation.
- Alternatives: one JSON file with questions and answers together (simpler, but a prompt builder could read answers by accident); questions that are only "hard" rather than inconsistent (cannot be checked against the text).
- Decision and rationale: (1) Questions and expected answers live in separate files (`eval/*_questions.json`, `eval/*_expected_answers.json`); only the question files may feed prompts. (2) "Unclear or conflicting" = the saved documents give different or inconsistent statements, and a correct answer reports the discrepancy (EQ5 APC/C subunits, EQ6 Rb phosphorylation). "Absent" = the topic is close to the collection's content but no document states the answer (EQ7 RB1 location, EQ8 CDK4/6 drug names); a correct answer says it is not in the documents. (3) Answerability is judged on the saved texts only; expected answers do not use outside knowledge and the absent answers do not state the real fact. (4) Each supporting passage is a verbatim quote with document and section, verified by `scripts/check_eval_data.py` to occur exactly once; `passage_ids` stay empty until M3. (5) For multi-document questions the checker requires each required passage to carry a term that occurs in its own document and in none of the other required documents. This is a necessary condition, not proof; the answers were also checked by reading. (6) The development set is another 8 questions with the same 2/2/2/2 split on different topics.
- Trade-offs: Quotes are tied to the exact saved texts, so any change to `data/docs` requires re-running the check. Conflicts between the documents are partly an artefact of excerpting and of mixing a textbook, a yeast-oriented summary and research reviews; this suits the test but should be said in the video.
- Consequences: Before a measured run: freeze questions, answers, scoring rubric and model settings, and record the collection hash. Never index `eval/`. Keep the collection and check script green: `python3 scripts/check_eval_data.py`.

### D-006: TDD function `resolve_citations` and its contract
- Date / Status: 2026-12-19 / Accepted (function approved by the student; layout and API are the minimal proposal below)
- Context: M2a-M2f and M3e. The model returns passage IDs; the program must turn them into citations whose text and URL come only from the stored passages, and must expose IDs the model invented.
- Alternatives: pytest (nicer output, but a new dependency, forbidden without approval); a validation function that only returns True/False (too thin: no rules to test); raising an exception on the first unknown ID (hides the valid citations and the other unknown IDs).
- Decision and rationale: Standard-library `unittest`, no dependencies. Code in `ragsource/citations.py`, tests in `tests/test_citations.py`. `resolve_citations(cited_ids, evidence_passages)`: `evidence_passages` are the passages actually sent to the model, each a mapping with `id`, `text`, `source_url`. Returns a `CitationResult` with `citations` (frozen `Citation(passage_id, text, source_url)`, in first-mention order, duplicates removed) and `unknown_ids` (IDs not in the evidence, same ordering and deduplication). Text and URL are copied from the evidence passage, never from the model output. Test command: `python3 -m unittest discover -s tests -t . -v`.
- Trade-offs: IDs must match exactly (no trimming or case folding): a near-miss ID counts as unknown, which is the safe direction. Layout `ragsource/` is provisional for later milestones.
- Consequences: M3 will call this function on the model's answer; M3e is verified end to end only then. Unit tests here prove the local rules only, not model behaviour.

## Pending decisions (not yet made)

Embedding model (must fit 8 GB RAM, ~7.8 GB free disk) · vector index · GraphRAG implementation (LightRAG suggested, not required) · answering model and OpenRouter budget · tokenizer for the 2,000-token limit · chunking and passage ID scheme · project layout and dependency tooling.
