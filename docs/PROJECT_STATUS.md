# RAGSource — Project Status (Exercise 1)

Source: official Assignment 3 PDF (page numbers below refer to it). Last updated: 2026-12-19 (M1 frozen; M2 TDD cycles done).

**Status values:** `Not started` · `In progress` · `Implemented` (code exists, unverified) · `Verified` (check run, evidence linked) · `Blocked` · `Open question`.
Nothing is marked Verified without evidence. Four tracks are kept apart: **Impl** (built), **Verif** (checked), **Demo** (shown in video), **Sub** (ready in submission package).

## A. General instructions

| ID | Requirement (page) | Acceptance criteria | Impl | Verif | Evidence / notes |
|---|---|---|---|---|---|
| G1 | GitHub repo (written text says private; see D-002), instructor `dk8827` invited (p.1) | Visibility per D-002; invitation pending or accepted | Not started | Not started | Repo is public per settled decision D-002. Pending invitation for `dk8827` reported in earlier inspection, to re-verify |
| G2 | Commit and push after meaningful changes (p.1) | Regular pushed history | In progress | Not started | Small commits pushed after each step (M1, M2) |
| G3 | Python CLI is sufficient; student plans and builds (p.1) | CLI entry point runs | Not started | Not started | |
| G4 | Interesting, non-trivial task choice, explained in video (p.1) | Subject justified as useful and challenging | In progress | Not started | Subject approved by student: the cell cycle and its biochemical regulation for medical admission exam preparation (syllabus: Alberts, MBoC 7th ed., ch. 17) |
| G5 | Read about each new tool; one change at a time: run, test, review, commit (p.1) | Student can explain each tool; small commits | In progress | Not started | |
| G6 | Proper logging with a logging library (p.1) | Timestamps, levels, run/operation context, key stages, timings, errors with exceptions, no secrets, no print-only | In progress | In progress | Logs also shown in video (p.11). CLI logs to git-ignored `logs/ragsource.log` with a run ID; the live smoke log and the CLI log were searched for the key value: 0 occurrences. Exception details on some paths still to review |
| G7 | Budget discipline (p.1) | Balance checked before/after experiments; cheap models; limits on calls/output; enough left for Assignment 4 | Not started | Not started | Key is in `.env` (not in the shell env). Balance (key info, read-only GET) 2026-12-19: before and after the smoke test usage $0.2005 of a $10 limit, $9.7995 remaining, unchanged (0 requests were served). Exa spend so far: about $0.041 (M1) |
| G8 | Keys kept out of Git/ZIP/recordings/traces/IDE settings; separate free Exa and Langfuse keys, no card (p.1) | Secret scan of repo and archive clean; `.env.example` has empty values | In progress | Not started | `.gitignore` created, scan pending |
| G9 | Own voice in video; no AI video/narration/TTS (p.1, p.11) | Student-recorded video | Not started | n/a | Student responsibility |

## B. Milestones

| ID | Requirement (page) | Acceptance criteria | Impl | Verif | Evidence / notes |
|---|---|---|---|---|---|
| M1a | Collection: 8-12 short documents saved locally via Exa (p.2) | Texts stored; each has title, source URL, retrieval date, stable doc ID | Implemented | Verified (live, 2026-12-19) | 8 docs D01-D08 in `data/docs/`, `data/manifest.json` (author, licence and version where stated, SHA-256), `NOTICE.md`; rebuild with `scripts/build_collection.py`. Exa use: 6 paid calls, about $0.041 (4 searches $0.035: 12+15+10+10 results; 2 `/contents` calls $0.006, the first from a build run that stopped on a licence check). PMC full text came from NCBI E-utilities (free). D03 licence version is unverified (see `NOTICE.md`). Collection approved by the student 2026-12-19 |
| M1b | Subject with entities recurring across documents and relationships (p.2) | Entities appear in several docs | Implemented | Verified by reading (2026-12-19) | All 8 saved texts read in full. Recurring entities: cyclin/CDK (8/8), checkpoint (6/8), p53, p21, RB/E2F, APC/C-Cdc20, DNA damage, cancer. Relationships confirmed in the text: DNA damage -> ATM-p53 -> p21 -> CDK inhibition / RB-E2F (D01, D04, D05); SAC -> MCC -> APC/C-Cdc20 -> securin and cyclin B -> Cdk1 inactivation -> Cdh1 (D06, D07, D08); p53 and RB targeted by tumour viruses (D03, D04). Genuine inconsistencies found: APC/C subunit count (D06 vs D08), cyclin D-CDK4/6 effect on Rb (inside D05), restriction point yeast vs animal (inside D02), number of cyclins (D01 vs D05) |
| M1c | Eight evaluation questions: 2 direct, 2 multi-document, 2 unclear/conflicting, 2 absent (p.2) | Categories checked against saved documents | Implemented | Verified (offline, 2026-12-19) | `eval/eval_questions.json` (EQ1-EQ8). `python3 scripts/check_eval_data.py` checks categories 2/2/2/2, quotes found exactly once in their section, 2+ passages for conflicts, none for absent, and for multi-document questions that each required document brings a term absent from the other required documents (necessary, not sufficient, evidence that no single document answers). Revised after review: EQ3 and EQ4 were answerable from one document (D04, D08) and were rewritten to need D05+D04 and D07+D08; EQ8 replaced by a non-clinical absent question (numerical cryo-EM resolution of the APC/C). Negative tests fail as expected. Categories approved as D-005 |
| M1d | Expected answers saved; supporting passage IDs added after M3; empty list allowed for absent; kept out of indexes and prompts (p.2) | Eval data file; grep confirms expected answers not in index/prompt inputs | Implemented | In progress | `eval/eval_expected_answers.json`: answer plus supporting document, section and verbatim quote (checked to occur exactly once in that section); `passage_ids` is `[]` and is filled in M3. Expected answers sit in separate files from the questions. `passage_ids` filled for all 26 supporting entries by `scripts/map_eval_passages.py` (each quote lies inside exactly one passage; `--check` verifies). `tests/test_isolation.py`: application code never mentions the expected-answer files; no expected answer text occurs in the collection or the saved index |
| M1e | Separate development questions; collection fixed during comparison (p.2) | Dev questions distinct from the eight; collection hash recorded at comparison | Implemented | In progress | `eval/dev_questions.json` (DQ1-DQ8, same 2/2/2/2 split, distinct text and topics from EQ1-EQ8, checked by the script). Collection hash `1e5023a600dc...` is stored in every eval file and in the manifest; the comparison run must record it again |
| M2a | At least one substantial function developed with TDD, used by the app (p.3) | Several rules, normal + edge/error cases; not a print/constant/pass-through | Implemented | Not started | `resolve_citations` in `ragsource/citations.py` (D-006): dedup, order, unknown-ID separation, text/URL copied from evidence. 7 tests. Now called by `answer_question` in `ragsource/answer.py`; the clause "used by the app" is met in code but only demonstrable once the CLI exists |
| M2b | At least two behaviours, each with separate Red then Green commit (p.3) | Pushed history shows failing test commit, then passing commit, per behaviour | Implemented | Verified (live, 2026-12-19) | Cycle 1: RED `eab6c41` -> GREEN `6aeb5c8`. Cycle 2: RED `908ee2c` -> GREEN `52fc307`. See section F |
| M2c | Red failures are behavioural, not import/syntax/package errors (p.3) | Recorded failing output reviewed | Implemented | Verified (live, 2026-12-19) | Cycle 1 RED: 3 `AssertionError` (skeleton returns `[]`). Cycle 2 RED: 4 `KeyError` raised inside the function on unknown IDs. No import or syntax errors. Outputs in section F |
| M2d | At least one real Refactor commit; no empty commits (p.3) | Tests green before/after | Implemented | Verified (live, 2026-12-19) | Refactor `cde9af6`: dedup extracted to `_unique_in_order`, seen-set removed. 7 tests green before and after |
| M2e | Offline unit tests, fixed local data, test doubles for network/LLM; test command in CLI help or PDF (p.3) | Runs without API access and keys | Implemented | In progress | Offline, stdlib only, inline fixtures: `python3 -m unittest discover -s tests -t . -v` (also in README). The CLI help does not exist yet; add the command there in M3 |
| M2f | Actual history preserved: no squashing or recreating (p.3) | History intact on GitHub | Implemented | In progress | Seven linear commits, all pushed to `origin/main`, no rewrite. Final check of the GitHub history stays for submission (S3) |
| M3a | Ordinary RAG: split into passages with stable IDs, embeddings, saved vector index (pp.2-3) | Local embedding model; index reused on restart | Implemented | Verified (live, 2026-12-19) | `ragsource/passages.py` (118 passages, <=200 MiniLM tokens, exact offsets), `ragsource/index.py` (NumPy matrix + JSON metadata in git-ignored `index/`), cached MiniLM `all-MiniLM-L6-v2` loaded offline. Build: `uv run python -m scripts.build_index` -> BUILT 118 passages (index step 4.7 s, model load ~10 s, 181 KB vectors). Second process: REUSED, index files byte-identical (SHA-256 compared); the embedding model still loads to embed queries. Offline tests: stale collection hash, other model, tampered vectors and missing files are refused; reuse embeds nothing; mutation check on the splitter fails 3 tests. Fresh-machine fetch: `scripts/fetch_models.py` (not run on an empty cache) |
| M3b | Retrieved passages with IDs go to the answering model (p.3) | | Implemented | In progress | `ragsource/retrieve.py`, `evidence.py`, `answer.py`: evidence block is `[ID] text` per passage. Verified offline with a fake LLM only (prompt contains the IDs); **Live (2026-12-19, DQ1): the free IDs were rate-limited (HTTP 429, 4 requests across two models); the paid `google/gemma-4-31b-it` succeeded on the first of 2 allowed requests**: valid JSON, 1 citation (D02-P2) matching the expected passage and literally stating the answer, prompt 2,154 / completion 53 tokens, 2.2 s, estimated cost $0.000452 (real charge unavailable, balance not yet updated). One development question only; see D-011 records |
| M3f | Interactive CLI: user selects method, asks a question, then can ask another or exit (p.2) | Repeated questions in one session; clean exit | Implemented | Verified (offline, 2026-12-19) | `uv run python -m ragsource` (`ragsource/cli.py`): method prompt, repeated questions, `/method`, `exit`/EOF; GraphRAG refused until built; a failed model call does not end the session. 6 scripted-session tests with a fake engine; startup without a question was run for real (models and saved index loaded, no external request) |
| M3c | CLI prints method and model, shows retrieval/answering progress (p.3) | | Implemented | Verified (offline, 2026-12-19) | Method and model printed at selection; progress lines (retrieving, evidence size, asking the model, checking citations) covered by a test with a fake engine. Not yet seen with a real answer |
| M3d | Prints answer, supporting quotes, passage IDs, source URLs; explains missing/unclear evidence (p.3) | | Implemented | Verified (offline, 2026-12-19) | Output shows status, answer, `[ID] URL` and the stored passage text, rejected IDs and an UNVERIFIED banner (test). Missing/conflicting evidence is the model's `status`; whether the real model uses it correctly is unmeasured |
| M3e | Code validates cited IDs exist; quotes built from saved passages (p.3) | Fabricated ID rejected; quote text comes from store | Implemented | Verified (offline, 2026-12-19) | `answer_question` calls `resolve_citations(cited_ids, evidence passages sent)`. Tests: invented ID and an existing-but-unsent ID land in `unknown_ids` and the answer is UNVERIFIED; citation text/URL equal the stored passage; invalid JSON gets one counted re-ask, then `failed`; evidence claims without citations are UNVERIFIED; mutation (ignore unknown IDs) fails a test. Live: one real answer was verified against its stored passage (DQ1); a fabricated ID has only been exercised with a fake model |
| M4a | GraphRAG: build and save graph from same documents (p.4) | Graph persisted and reused | Not started | Not started | Proposal D-014 (minimal custom graph, `index/graph.json`, one extraction call per passage, estimated $0.03-0.06 and 6-10 hours) waits for approval. Nothing implemented |
| M4b | Retrieval via entities and relationships; inspect a used relationship and its supporting passages (p.4) | Text list of nodes, relationships, passage IDs | Not started | Not started | D-014 design: nodes and edges store our passage IDs; `/graph <entity>` prints node, edges and supporting passage texts |
| M4c | User selects method; same answering model and instructions (p.1, p.4) | | Not started | Not started | Model fixed by D-013: paid `google/gemma-4-31b-it` for both methods (approved by the student). Code default still `:free` until the small implementation step in D-013 |
| M4d | Evidence to LLM at most 2,000 tokens (IDs, labels, graph descriptions, summaries); the question and fixed answer instructions are **excluded** from the allowance; same tokenizer for both; name and count displayed; label as estimate if tokenizer unavailable; collection larger than allowance (p.4) | Enforced in code and test; counts shown | Implemented | In progress | `build_evidence` (whole passages only, count on the finished block). The exact Gemma 4 tokenizer (public, not gated; files fetched, no weights) counts evidence; question and instructions are outside the block. Offline test with all 118 passages offered: block <= 2,000 Gemma tokens, > 1,800 used, others skipped. Dev-question check: 14-18 passages, 1,946-1,992 tokens. Ordinary RAG only; the graph method must use the same function. Provider-reported prompt tokens are not yet compared (no live call). The CLI display of name and count is not built |
| M5a | Langfuse stores the eight-question dataset and traces both methods, including passages sent to model (p.4) | Dataset and traces visible in Langfuse | Not started | Not started | Free keys not yet configured |
| M5b | Run both methods on all eight, same settings, no history; reuse indexes; query and LLM-response caches disabled (p.4) | Each run retrieves and generates | Not started | Not started | |
| M5c | Per result: answer correct/partly/incorrect and citation support, judged against expected answers by reading cited text (p.4) | Judgments recorded | Not started | Not started | Student may judge |
| M5f | Display every evaluated answer and its citations (p.4) | All 8 questions x 2 methods shown | Not started | Not started | |
| M5d | Table: one row per question and method with both judgments, elapsed time, tokens or cost (p.4) | Failed runs included; unavailable marked | Not started | Not started | |
| M5e | Full-query timing including retrieval-time model calls; indexing time and model usage recorded separately (p.4) | | Not started | Not started | |
| OPT | Optional challenge: improve retrieval on fresh questions (p.4) | Only after all mandatory items are Verified | Not started | n/a | Not required |

## C. Video demonstration (pp.4, 11) — 5-8 min, own voice, readable, keys hidden

| ID | Item | Evidence source | Demo |
|---|---|---|---|
| V1 | TDD function: what, why tested, where used; commit history of both behaviours; one cycle's failing then passing run; passing tests after refactor with explanation; run current tests | Dev recording or rerun commits in separate checkout | Not started |
| V2 | Collection and a saved document with original source URL | | Not started |
| V3 | One question in both modes; answers; open cited passages | | Not started |
| V4 | Multi-document question: graph relationships and source passages; did they help | | Not started |
| V5 | Question with missing or conflicting information; does response match evidence | | Not started |
| V6 | All eight results and indexing measurements; open one Langfuse trace, point to a decision that explains a result | | Not started |
| V7 | Program logs displayed and explained (p.11) | | Not started |
| V8 | Say what was recorded earlier if a provider is unavailable (p.11) | | Not started |

## D. Submission (p.11)

| ID | Requirement | Sub |
|---|---|---|
| S1 | Fresh-copy check of install and startup; dependency files, lock file if used, tests, example settings with empty keys; launch commands in help or PDF | Not started |
| S2 | Package contents: saved document texts, source references, eight questions with expected answers, comparison results, index-building code, TDD tests and fixed test data | Not started |
| S3 | TDD commit history on GitHub (not required in ZIP) | Not started |
| S4 | Video on Google Drive, Anyone-with-link Viewer, tested signed out in private window | Not started |
| S5 | `assignment3.pdf`: exercise number, project folder name, clickable repo and video links, `dk8827` access or active invitation confirmed | Not started |
| S5b | PDF ends with the exact heading `What was not done:`. Write `None` only if all required work is complete and works; otherwise list each unfinished or broken part, its exercise and what happens. A completed experiment with model mistakes is valid | Not started |
| S6 | `assignment3.zip` top level: PDF plus project folders; excludes secrets, `.env`, `.git`, venvs, model weights, caches, recordings; same PDF inside | Not started |
| S6b | Upload **both** `assignment3.pdf` and `assignment3.zip` to Moodle; reopen uploaded files, check links and ZIP contents; videos stay on Drive | Not started |
| S7 | Freeze submission revision once mandatory work and evidence are ready; local, remote and archive revisions agree | Not started |

## E. Open items

- Subject approved (cell cycle, D-004); collection D01-D08 approved 2026-12-19; question categories (D-005) approved. Embedding model, vector index, answering model, tokenizer, chunking and IDs: **accepted** with five conditions in D-007 to D-012 (2026-12-19); answering model recommended `google/gemma-4-31b-it:free`; nothing installed, downloaded or inferred yet; install and model download still need a go-ahead. GraphRAG implementation: D-014 proposed (custom minimal graph recommended over LightRAG), not yet approved. Answering model: paid `google/gemma-4-31b-it` approved (D-013); the run-level budget figures there still need the student's confirmation. TDD function and layout: D-006.
- **Resolved (2026-12-19):** after the student's disk cleanup free space is about 19 GiB; Torch work resumed. **Earlier stop condition:** free disk was 7.00 GiB before the install, 6.31 after, 5.31 after the unit tests plus the first smoke attempt, 4.29 after the smoke test. My project files are under 1 MB; the drops coincide with Torch runs and with heavy macOS swap (5.8 GB used), so the cause is memory pressure writing swap to the system disk. Work that loads Torch stays paused until the student decides how to free space or memory.
- Moodle deadline: not in the PDF; student to record here.

## F. M2 TDD evidence (live, 2026-12-19, Python 3.14.7, `unittest`, no network)

Test command: `python3 -m unittest discover -s tests -t . -v`

| Step | Commit | Run result |
|---|---|---|
| Decision D-006 | `60260f1` | docs only |
| Cycle 1 RED | `eab6c41` | 3 tests, `FAILED (failures=3)`: `AssertionError: Lists differ: [] != ['D05-P2', 'D01-P1']` (skeleton returns an empty result) |
| Cycle 1 GREEN | `6aeb5c8` | `Ran 3 tests ... OK` |
| Cycle 2 RED | `908ee2c` | 7 tests, `FAILED (errors=4)`: `KeyError: 'D99-P9'` etc., raised inside `resolve_citations` (it crashes on IDs missing from the evidence). 3 earlier tests still pass |
| Cycle 2 GREEN | `52fc307` | `Ran 7 tests ... OK` |
| REFACTOR | `cde9af6` | `Ran 7 tests ... OK` (before and after) |

Refactoring rationale: after GREEN 2 one loop mixed deduplication (a `seen` set with `continue`), partitioning into known and unknown, and building citations. Extracting `_unique_in_order` (`dict.fromkeys`) makes each step a single clear job and removes the mutable `seen` state; behaviour is unchanged and the 7 tests are the safety net. Cycle-1 RED used a skeleton (types plus a function returning an empty result) so the failure is behavioural rather than an `ImportError`.

Limits of this evidence: unit level only. It proves the local rules of `resolve_citations`; it says nothing about whether a real model returns valid IDs. Raw outputs were kept in the session scratchpad, not in the repo. The video still needs a live replay (V1).
