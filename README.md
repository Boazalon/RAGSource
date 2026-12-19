# RAGSource

Python CLI that answers questions over a fixed document collection with RAG or GraphRAG and verified citations (Assignment 3, Exercise 1).

## Tests

Offline unit tests (standard library only, no network or API keys):

```
python3 -m unittest discover -s tests -t . -v
```

Evaluation data consistency check: `python3 scripts/check_eval_data.py`
