"""Fill ``passage_ids`` in the expected-answer files from each supporting verbatim quote.

A quote maps to the passage whose source span contains it entirely. Exactly one passage
must contain it; otherwise the script stops. Uses the chunking code, not the index, and
reads only the expected-answer files (never questions, indexes or prompts).

Run: uv run python -m scripts.map_eval_passages          (write)
     uv run python -m scripts.map_eval_passages --check  (verify only, exit 1 on difference)
"""
import json
import logging
import sys
from pathlib import Path

from ragsource.collection import ROOT, load_collection
from ragsource.passages import split_document
from ragsource.tokens import load_counter

log = logging.getLogger("map_eval_passages")
FILES = ("eval/eval_expected_answers.json", "eval/dev_expected_answers.json")
MAX_TOKENS = 200


def passage_ids_for(quote, doc_passages, text):
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        raise SystemExit(f"quote not found exactly once: {quote[:60]!r}")
    found = [p.id for p in doc_passages if p.start <= start and start + len(quote) <= p.end]
    if len(found) != 1:
        raise SystemExit(f"quote spans {len(found)} passages: {quote[:60]!r}")
    return found


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    check = "--check" in sys.argv
    documents, collection_sha = load_collection()
    count = load_counter()
    texts = {d["doc_id"]: d["text"] for d in documents}
    passages = {d["doc_id"]: split_document(d["text"], d["doc_id"], count, MAX_TOKENS) for d in documents}
    differences = 0
    for name in FILES:
        path = Path(ROOT) / name
        data = json.loads(path.read_text(encoding="utf8"))
        if data["collection_sha256"] != collection_sha:
            raise SystemExit(f"{name}: collection hash differs from the manifest")
        changed = 0
        for answer in data["answers"]:
            for support in answer["supporting"]:
                ids = passage_ids_for(support["quote"], passages[support["doc_id"]], texts[support["doc_id"]])
                if support.get("passage_ids") != ids:
                    changed += 1
                    support["passage_ids"] = ids
        log.info("%s: %d supporting entries %s", name, changed, "differ" if check else "updated")
        differences += changed
        if changed and not check:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    sys.exit(1 if (check and differences) else 0)


if __name__ == "__main__":
    main()
