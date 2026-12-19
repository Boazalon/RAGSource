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

## Proposed decisions for ordinary RAG (D-007 to D-012) — awaiting student approval

Status of everything below: **Proposed**. Nothing is implemented, installed or called. Facts were measured locally on 2026-12-19 (read-only): free disk 6.2 GiB (down from ~7.8 GB earlier), 8 GB RAM (Apple M2), collection = 8 documents, 10,444 words (about 14k tokens, estimate), 137 paragraphs, `OPENROUTER_API_KEY` not set. Cached locally: `sentence-transformers/all-MiniLM-L6-v2` (87 MB, snapshot `1110a243`, Apache-2.0 per its model card, `max_seq_length` 256, 384 dimensions, WordPiece tokenizer) and Ollama `qwen3:0.6b` (522 MB). Python 3.14.7 (system, only `numpy` installed) and 3.12.14 (uv). No Torch or any other model library is installed.

**One shared design rule for GraphRAG later:** every retrieval method produces *evidence items* (`id`, `label`, `text`, `source_url`) that pass through the same budget builder (D-010), the same prompt and the same `resolve_citations` (D-012). The passage store (D-007) is the single source of truth for text and IDs; a future graph stores only passage IDs as provenance on its nodes and edges. Method-specific code stops at "which evidence items, in what order".

### D-007: Chunking strategy and stable passage IDs
- Date / Status: 2026-12-19 / Proposed
- Context: Requirement M3a (passages with stable IDs), M3e (quotes come from stored passages), M1d (eval `passage_ids` filled after this). Documents are plain text with `##` headings and blank-line paragraphs; paragraphs average about 76 words.
- Alternatives: (a) fixed-size windows with overlap (simple, but cuts sentences, duplicates text that then spends the 2,000-token budget twice, and splits the verbatim quotes in `eval/`); (b) one passage per document or per section (too coarse: 8 to ~30 passages, wasteful for a 2,000-token budget); (c) content-hash IDs (stable under reordering, but unreadable and error-prone for a model to copy); (d) semantic or LLM-based chunking (extra model, cost and non-determinism, unjustified for 8 documents).
- Decision and rationale: **Paragraph-based chunking, no overlap.** Split each document on blank lines, keep the nearest `##` heading as `section` metadata (headings are not passages). Merge consecutive paragraphs within the same section until adding the next would exceed **200 tokens** (measured with the D-010 tokenizer, below the embedding model's 256-token limit, so nothing is silently truncated when embedding). A single paragraph above 200 tokens is split at sentence boundaries. IDs are **`<doc_id>-P<n>`**, `n` = 1-based position in document order (`D05-P2`, the form already used by D-006). Same texts plus same parameters always give the same IDs. Each stored passage keeps `doc_id`, `section`, `text`, character offsets in the source file, a SHA-256 of its text and `source_url` from `data/manifest.json`. Stored in `index/passages.json`.
- Trade-offs: Readable sequential IDs are stable only while the documents and chunking parameters are unchanged; any change shifts IDs. This is acceptable because the collection is frozen (M1e) and the index metadata records the collection hash and parameters so a mismatch is detected, not silently used. Expected passage count roughly 60 to 90 (estimate, to be measured; the real number goes into the evidence file).
- Consequences: A pure function `split_document(text, doc_id, ...)` with offline unit tests on small fixed fixtures. Eval `passage_ids` are filled by locating each expected verbatim quote inside a stored passage (script, then reviewed by the student), not by hand. The IDs must not be changed after the eval freeze.

### D-008: Local embedding model
- Date / Status: 2026-12-19 / Proposed
- Context: M3a (local embedding model). Constraints: 8 GB RAM, ~6.2 GiB free disk, no paid calls, offline use after setup.
- Alternatives: (a) **`all-MiniLM-L6-v2`, already cached** (87 MB, 384-d, 22M parameters, English, runs in well under 1 GB RAM); (b) `BAAI/bge-small-en-v1.5` or `e5-small-v2` (about 130 MB download, usually somewhat better retrieval, need a query prefix, new download); (c) Ollama embedding model (needs a pull; Ollama not otherwise used); (d) hosted embeddings via API (breaks "local", costs budget); (e) larger models such as `bge-base`/`bge-m3` (0.4 to 2 GB, too heavy for this disk and RAM).
- Decision and rationale: **`sentence-transformers/all-MiniLM-L6-v2`**, pinned to the cached snapshot revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, loaded offline (`local_files_only`). It is the only candidate that needs no download, and with ~70 passages retrieval quality differences between small models are unlikely to dominate answer quality (assumption, to be checked by the evaluation, not proven).
- Trade-offs: Weaker on biomedical vocabulary than domain or larger models; 256-token window (handled by the 200-token chunks). Requires the `sentence-transformers` package and therefore **PyTorch**, which is the largest dependency in the whole project (see D-012; its installed size is not yet measured).
- Consequences: The model name, revision and normalisation are written into the index metadata (D-009). Swapping the model later only means rebuilding the index (seconds for ~70 passages). Verification: a smoke check that embeds two known sentences offline, and a check that retrieval ranks the passage containing an eval quote in the top results for the development questions (not the eight evaluation questions).

### D-009: Persistent vector index
- Date / Status: 2026-12-19 / Proposed
- Context: M3a (saved vector index reused on restart). Size: about 70 vectors of 384 float32 values (about 100 KB).
- Alternatives: (a) **NumPy matrix saved as `.npy` plus JSON metadata, exact cosine search by dot product**; (b) FAISS (fast approximate search, native dependency, pointless below millions of vectors); (c) Chroma or LanceDB (a database and a larger dependency tree, hides the data that the video should show); (d) SQLite with vector extension (extra extension).
- Decision and rationale: **Option (a).** Vectors are L2-normalised, so cosine similarity is one matrix-vector product. Files in `index/` (git-ignored, rebuilt by a script and by a CLI command): `embeddings.npy`, `passages.json`, `index_meta.json` (embedding model and revision, tokenizer, chunking parameters, `collection_sha256` from the manifest, build time, build duration). On startup the CLI loads the files and **refuses to use them if the metadata does not match** the current collection hash, model or parameters. NumPy is already installed and is a dependency of sentence-transformers anyway.
- Trade-offs: No approximate search or filtering; irrelevant at this scale. If the collection grew 1000 times, this decision would be revisited.
- Consequences: Indexing time and model usage are logged separately from query cost (M5e). Verification: build twice and compare hashes; restart and confirm the second start reuses the files without loading the embedding model for indexing; modify metadata and confirm refusal.

### D-010: Evidence tokenizer and the 2,000-token limit
- Date / Status: 2026-12-19 / Proposed
- Context: M4d (evidence at most 2,000 tokens; the question and fixed answer instructions are excluded; same tokenizer for both methods; tokenizer name and count displayed; label as estimate if the tokenizer is unavailable; collection must be larger than the allowance). The answering model is chosen separately and its exact tokenizer is not necessarily available locally.
- Alternatives: (a) **the cached MiniLM WordPiece tokenizer**, loaded from the cached `tokenizer.json` with the `tokenizers` library; (b) `tiktoken` (`cl100k_base`, new dependency, downloads its vocabulary file on first use unless cached); (c) the tokenizer of the chosen free model (may not be published or may be heavy; changes if the model changes); (d) word or character count (not a tokenizer, weak as evidence).
- Decision and rationale: **Option (a)**, one tokenizer for both methods and for chunking (D-007). It is available offline with no download, deterministic, and fixed even if the answering model changes, which keeps the budget comparable across runs. WordPiece splits rare biomedical words into more pieces than a typical BPE tokenizer, so it probably over-counts rather than under-counts relative to the answering model (expectation, unverified; the CLI will show the provider's reported prompt tokens next to ours as a cross-check). The CLI displays: tokenizer name, evidence token count, the limit (for example `evidence: 1,874 / 2,000 tokens (MiniLM WordPiece, estimate for the answering model)`).
- Decision on counting: the budget applies to the **evidence block exactly as sent** (passage IDs, labels, separators and texts, later also graph descriptions and summaries). It excludes the question and the fixed instructions. `build_evidence(items, limit, count_tokens)` takes items in retrieval rank order, adds each whole item that still fits (an item that does not fit is skipped and the next, smaller one is tried), and never cuts a passage, so quotes stay verbatim. Collection size is about 14k estimated tokens against a 2,000 limit, so it exceeds the allowance about seven times (to be measured and shown).
- Trade-offs: The count is exact for our tokenizer and only an estimate for the answering model, and the label says so. A skipped passage can leave a little of the budget unused.
- Consequences: Unit tests with a fake counter (for example one token per word) cover: exact limit, an item too large, order preserved, empty input. Verification: a test on the real tokenizer that the full block for the largest allowed evidence is at most 2,000.

### D-011: Answering model and client
- Date / Status: 2026-12-19 / Proposed (model ID to be fixed only after a list of available models is read, see below)
- Context: M3b, M4c (same model and instructions for both methods), G7 (budget shared with Assignment 4), the key is not set in this environment. Evaluation is 8 questions times 2 methods plus development questions, each call about 2,000 evidence tokens plus a short prompt and an answer of a few hundred tokens.
- Alternatives: (a) **a free model on OpenRouter** (`:free` suffix) through the OpenAI-compatible chat endpoint; (b) a cheap paid OpenRouter model (cost for the full evaluation is expected to be a few cents, estimate to be checked against the listed prices); (c) local `qwen3:0.6b` through Ollama (already on disk, but 0.6B parameters is in my assessment too weak for following a JSON citation contract and judging missing or conflicting evidence, and it would make the comparison measure the model rather than the retrieval; not measured); (d) local larger model (does not fit the disk).
- Decision and rationale: **Option (a) with option (b) as the fallback**, one model for both methods, `temperature` 0, output limit about 500 tokens, timeout 60 s, at most 2 retries on 429 or 5xx (each retry counted and logged), no caching of responses. Free models can be rate-limited, replaced or withdrawn without notice, so every run records the exact model ID, date and settings. The client is a small module `ragsource/llm.py` using `httpx` (probably already installed through `huggingface_hub`, to verify) against `https://openrouter.ai/api/v1/chat/completions`; the `openai` SDK is not needed. Tests use a hand-written fake with the same interface.
- Step required before this is final: **one read-only request to the OpenRouter model list** (a documented GET, no generation, no spending) to choose a free model with enough context window and instruction-following, and to read the actual free-tier limits. This needs the student's approval; whether the list endpoint works without a key is unverified. Until then no model ID is named here, on purpose, because I have not verified what is currently offered.
- Trade-offs: Quality and availability of free models vary; non-zero temperature randomness is removed but determinism is not guaranteed by providers. The evaluation reports mistakes of the model as findings, not as defects to hide.
- Consequences: The key goes to `.env` only (the example file already has the variable). Balance is checked before and after every paid or quota-limited experiment, with the student's agreed allowance. Verification at the end is a live run; the unit and integration tests prove only our code around the model.

### D-012: Answer contract, `resolve_citations` integration and dependency tooling
- Date / Status: 2026-12-19 / Proposed
- Context: M3b-M3e, M2a ("used by the app"), D-006. The model must cite only IDs it was given; the program, not the model, produces citation text and URLs.
- Alternatives: (a) free-text answer with `[D05-P2]` markers parsed by regex (fragile, hard to separate answer from citations); (b) provider tool or function calling (not guaranteed on free models); (c) **a JSON object requested in the prompt and parsed strictly**.
- Decision and rationale: **Option (c).** Fixed instructions ask for JSON: `{"status": "answered" | "partial" | "not_in_documents" | "conflicting", "answer": "...", "cited_ids": ["D05-P2", ...]}`. Pipeline: `question → retrieve (ranked passages) → build_evidence (D-010) → prompt → LLM → parse JSON → resolve_citations(cited_ids, evidence_passages_sent) → print`. The second argument is exactly the passages that were sent, so an ID that exists in the collection but was not in the evidence still counts as unknown. The CLI prints the method, model, evidence token count, the answer, the status, each citation as ID, source URL and the stored passage text (from `Citation`, never from the model) and, separately, any `unknown_ids` flagged as rejected. If the output is not valid JSON, the run is recorded as failed with the raw text kept in the log (no silent repair; at most one bounded re-ask, counted). `not_in_documents` and `conflicting` statuses are how the CLI explains missing or unclear evidence (M3d).
- Dependency tooling (needs approval before any install): **`uv` with a `pyproject.toml` and `uv.lock`, Python 3.12** (the interpreter uv already has). Reason: PyTorch wheel availability for Python 3.14 is unverified, so choosing 3.12 avoids a known risk; the existing standard-library tests keep working on both. Runtime dependencies expected: `sentence-transformers` (brings `torch`, `transformers`, `tokenizers`, `numpy`), nothing else for ordinary RAG. **Before installing, measure the real download and installed size with a dry-run and stop if it threatens the 6.2 GiB free disk** (an abort threshold of about 2 GB is proposed). Fallback if Torch does not fit: ONNX Runtime with the same model exported once (needs a download not currently on disk).
- Trade-offs: JSON from a small free model can fail; this is measured and reported, and `resolve_citations` makes failure safe (no fabricated citation reaches the user). Python 3.12 differs from the interpreter used so far; unit tests must pass on both before the switch.
- Consequences: Suggested order of small verifiable changes after approval: (1) `split_document` with offline tests; (2) tokenizer wrapper and `build_evidence` with tests; (3) approved dependency install after the size dry-run; (4) index build, save, load, metadata check; (5) `llm.py` with a fake and, after approval, one live call; (6) answer pipeline calling `resolve_citations`; (7) interactive CLI with method choice, logging and the test command in help. Each step records its requirement ID in the commit and the status file.

## Pending decisions (not yet made)

GraphRAG implementation (LightRAG suggested, not required; its indexing needs an LLM and must be budgeted separately) · Langfuse setup and the scoring procedure for evaluation · the proposals D-007 to D-012 above await approval.
