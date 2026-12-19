"""Offline smoke test: load the cached MiniLM model and embed three sentences.

Run: HF_HUB_OFFLINE=1 uv run python -m scripts.embedding_smoke
Fails (does not download) if the pinned model revision is not in the local cache.
"""
import logging
import time

import numpy as np

from ragsource.tokens import MODEL_NAME, MODEL_REVISION

log = logging.getLogger("embedding_smoke")
SENTENCES = [
    "Cyclin-dependent kinases drive the cell through the cell cycle.",
    "CDK and cyclin complexes regulate progression of the cell cycle.",
    "The weather in Tel Aviv is sunny in July.",
]


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from sentence_transformers import SentenceTransformer

    started = time.perf_counter()
    model = SentenceTransformer(MODEL_NAME, revision=MODEL_REVISION, local_files_only=True)
    log.info("model loaded in %.2fs (max_seq_length=%s)", time.perf_counter() - started, model.max_seq_length)
    started = time.perf_counter()
    vectors = model.encode(SENTENCES, normalize_embeddings=True)
    log.info("encoded %d sentences in %.3fs, shape=%s dtype=%s", len(SENTENCES), time.perf_counter() - started, vectors.shape, vectors.dtype)
    sims = vectors @ vectors.T
    log.info("norms=%s", np.round(np.linalg.norm(vectors, axis=1), 4))
    log.info("similar pair (0,1)=%.3f  unrelated (0,2)=%.3f", sims[0, 1], sims[0, 2])
    assert vectors.shape == (3, 384)
    assert sims[0, 1] > sims[0, 2], "related sentences should be closer than unrelated ones"
    log.info("smoke test OK")


if __name__ == "__main__":
    main()
