# RAGSource

Python CLI that answers questions about a fixed collection of eight open-licensed documents on the cell cycle, with ordinary RAG or GraphRAG, and shows the exact passages behind each answer (Assignment 3, Exercise 1). Every citation is checked by code: the displayed quote and URL always come from the saved passages, never from the model.

Requirements, decisions and evidence: [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md), [docs/DECISIONS.md](docs/DECISIONS.md), [docs/evidence/](docs/evidence/). Sources and licences of the documents: [NOTICE.md](NOTICE.md).

## Setup (fresh clone)

Needs [uv](https://docs.astral.sh/uv/) and about 1 GB of disk for the environment plus about 120 MB for the model files.

```
uv sync                                  # locked environment (uv.lock), Python 3.12
cp .env.example .env                     # then fill in the keys you need (see "Keys")
uv run python -m scripts.fetch_models    # downloads the pinned embedding model and the Gemma tokenizer files if missing (network, once)
HF_HUB_OFFLINE=1 uv run python -m scripts.build_index        # builds the vector index (reused if already valid)
uv run python -m scripts.build_graph --merge-only            # rebuilds the graph offline from docs/evidence/graph_build.json (no model call)
```

`index/` is git-ignored and rebuilt by these two commands. Building the graph from scratch (`--full`) calls the paid model and is not needed.

## Using the CLI

```
HF_HUB_OFFLINE=1 uv run python -m ragsource            # choose rag or graph, then ask questions; --help lists the options and the test command
HF_HUB_OFFLINE=1 uv run python -m ragsource --method graph
```

In a session: type a question; `/method` switches the method; `/graph <entity>` shows a graph node with its relationships, quotes and source passages; `/passage <ID>` shows a stored passage; `exit` quits. The CLI prints the method, the model and the evidence token count and tokenizer, and marks answers whose citations could not be verified. **Each question uses at most 3 API requests** (retries and JSON re-asks included); this needs `OPENROUTER_API_KEY` and spends a few hundredths of a cent per question.

Logs: `logs/ragsource.log` (git-ignored), one line per event with timestamp, level, run ID and component: start-up stages with durations, question received, retrieval duration, each model call (status, time), query completion (status, citations, tokens, time) and errors with tracebacks. Keys are never logged.

## Tests and verification (offline, no keys, no network, no paid calls)

```
uv run python -m unittest discover -s tests -t . -v        # all automated tests
python3 scripts/check_eval_data.py                          # evaluation data: categories, quotes, collection hash
uv run python -m scripts.map_eval_passages --check          # evaluation quotes still map to the same passage IDs
uv run python -m scripts.verify_graph                       # graph provenance: every stored quote occurs in its passage
HF_HUB_OFFLINE=1 uv run python -m scripts.check_graph_retrieval   # GraphRAG retrieval on the development questions
```

The TDD function is `resolve_citations` (`ragsource/citations.py`, tests in `tests/test_citations.py`); its Red, Green and Refactor commits are in the Git history.

## Evaluation (done once; frozen)

The protocol is frozen in `eval/protocol.json`. The measured run `83c9fe20` (8 questions x 2 methods) is saved in `eval/runs/` together with the judgments and the comparison table (`comparison_83c9fe20.md`, `.csv`). **Do not rerun it to improve results.** The runner refuses to start unless the live pipeline equals the protocol and the student passes `--approved-by-student`; it is paid (about $0.008) and needs Langfuse keys. Rebuild the table from the saved records, offline:

```
uv run python -m scripts.make_comparison eval/runs/measured_83c9fe20.jsonl
```

Commands that need keys and network (not required to use or test the program): `scripts.run_eval`, `scripts.upload_dataset`, `scripts.verify_trace`, `scripts.verify_measured_links` (Langfuse), `scripts.build_collection` (Exa), `scripts.build_graph --full`, `scripts.live_smoke`.

## Keys

Keys live only in `.env` (git-ignored; `.env.example` has empty values): `OPENROUTER_API_KEY` (the CLI), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (Langfuse scripts), `EXA_API_KEY` (only to rebuild the collection). The CLI needs only the first.
