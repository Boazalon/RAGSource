# RAGSource

Python CLI that answers questions over a fixed document collection with RAG or GraphRAG and verified citations (Assignment 3, Exercise 1).

## Tests

Offline unit tests (standard library only, no network or API keys):

```
uv run python -m unittest discover -s tests -t . -v
```

Evaluation data consistency check: `python3 scripts/check_eval_data.py`

## Setup and index

```
uv sync                                   # Python 3.12 environment
uv run python -m scripts.fetch_models     # fetches the pinned embedding model and the Gemma tokenizer files if missing
HF_HUB_OFFLINE=1 uv run python -m scripts.build_index   # builds the index, or reuses the saved one
uv run python -m scripts.map_eval_passages --check      # eval quotes still map to the same passages
```

## Using the CLI

```
HF_HUB_OFFLINE=1 uv run python -m ragsource            # choose rag or graph, then ask questions
```

GraphRAG needs `index/graph.json` (built once with `uv run python -m scripts.build_graph --full`, which calls the paid model; or rebuilt offline from the saved evidence with `--merge-only`). Inside a session: `/method` switches method, `/graph <entity>` shows a graph node with its relationships, quotes and source passages, `/passage <ID>` shows a stored passage, `exit` quits. Offline checks of the graph: `uv run python -m scripts.verify_graph` and `HF_HUB_OFFLINE=1 uv run python -m scripts.check_graph_retrieval`.

## Evaluation (protocol frozen in `eval/protocol.json`)

```
uv run python -m scripts.run_eval --dev DQ3 --method graph --tracer local   # one development question, at most 2 model requests and $0.02
uv run python -m scripts.run_eval --measured --approved-by-student          # the 16 measured runs; not run yet
```

Both modes first compare the live pipeline with the frozen protocol and stop on any difference. The measured mode needs the student's explicit approval. Langfuse (`--tracer langfuse`) needs keys in `.env` and the `langfuse` package (see D-016).

Langfuse setup: put `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` in `.env`, then `uv run python -m scripts.upload_dataset` (uploads the eight items and reads them back) and `uv run python -m scripts.run_eval --dev DQ3 --method graph --tracer langfuse`.

Check a trace remotely against its local report: `uv run python -m scripts.verify_trace docs/evidence/dev_trace_DQ3_graph_langfuse.json`.

Measured run and scoring: `uv run python -m scripts.run_eval --measured --approved-by-student --tracer langfuse` (done once, run `83c9fe20`; do not rerun to improve results), `uv run python -m scripts.verify_measured_links eval/runs/measured_83c9fe20.jsonl` (reads every trace and link back from Langfuse), `uv run python -m scripts.make_comparison eval/runs/measured_83c9fe20.jsonl` (rebuilds the table in `eval/runs/comparison_83c9fe20.md` and `.csv` for manual scoring).
