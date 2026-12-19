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
