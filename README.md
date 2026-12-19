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
