"""Build (or reuse) the vector index and print a summary.

Run: uv run python -m scripts.build_index   [--rebuild]
"""
import logging
import sys
import time

from ragsource.collection import load_collection
from ragsource.embeddings import MiniLMEmbedder
from ragsource.index import load_or_build
from ragsource.tokens import MODEL_NAME, MODEL_REVISION, TOKENIZER_LABEL, load_counter

log = logging.getLogger("build_index")
INDEX_DIR = "index"
MAX_TOKENS = 200


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    started = time.perf_counter()
    documents, collection_sha = load_collection()
    count_tokens = load_counter()
    embedder = MiniLMEmbedder()  # model load time is part of the run, reported below
    log.info("model ready after %.2fs", time.perf_counter() - started)
    directory = INDEX_DIR
    if "--rebuild" in sys.argv:
        import shutil
        shutil.rmtree(directory, ignore_errors=True)
    index, reused = load_or_build(directory, documents, collection_sha, embedder, count_tokens,
                                  MODEL_NAME, MODEL_REVISION, TOKENIZER_LABEL, MAX_TOKENS)
    log.info("index %s: %d passages, collection %s..., total %.2fs", "REUSED" if reused else "BUILT",
             len(index.passages), collection_sha[:12], time.perf_counter() - started)


if __name__ == "__main__":
    main()
