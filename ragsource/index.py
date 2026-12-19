"""Persistent exact-cosine vector index over passages (D-009)."""
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ragsource.passages import split_document

log = logging.getLogger("ragsource.index")
SCHEMA_VERSION = 1
# Metadata keys that must match for a saved index to be reused.
IDENTITY_KEYS = (
    "schema_version", "collection_sha256", "embedding_model", "embedding_revision",
    "chunk_tokenizer", "max_tokens", "n_passages", "embeddings_sha256",
)


class IndexMismatch(Exception):
    """The saved index does not belong to the current collection, model or parameters."""


@dataclass
class VectorIndex:
    passages: list  # dicts: id, doc_id, section, text, start, end, source_url, sha256
    matrix: np.ndarray  # (n, d) float32, rows L2-normalised
    meta: dict

    def search(self, query_vector, k):
        """Top ``k`` ``(passage, score)`` by cosine similarity, best first (ties keep document order)."""
        scores = self.matrix @ np.asarray(query_vector, dtype=np.float32)
        order = np.argsort(-scores, kind="stable")[:k]
        return [(self.passages[i], float(scores[i])) for i in order]


def _matrix_hash(matrix):
    return hashlib.sha256(np.ascontiguousarray(matrix).tobytes()).hexdigest()


def build_index(documents, collection_sha256, embed, count_tokens, embedding_model, embedding_revision,
                chunk_tokenizer, max_tokens):
    started = time.perf_counter()
    passages = []
    for doc in documents:
        for p in split_document(doc["text"], doc["doc_id"], count_tokens, max_tokens):
            passages.append({
                "id": p.id, "doc_id": p.doc_id, "section": p.section, "text": p.text,
                "start": p.start, "end": p.end, "source_url": doc["source_url"],
                "sha256": hashlib.sha256(p.text.encode("utf8")).hexdigest(),
            })
    matrix = np.asarray(embed([p["text"] for p in passages]), dtype=np.float32)
    meta = {
        "schema_version": SCHEMA_VERSION, "collection_sha256": collection_sha256,
        "embedding_model": embedding_model, "embedding_revision": embedding_revision,
        "chunk_tokenizer": chunk_tokenizer, "max_tokens": max_tokens, "n_passages": len(passages),
        "embeddings_sha256": _matrix_hash(matrix), "dimensions": int(matrix.shape[1]),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "build_seconds": round(time.perf_counter() - started, 3),
    }
    log.info("built index: %d passages, %d dims, %.2fs", len(passages), matrix.shape[1], meta["build_seconds"])
    return VectorIndex(passages, matrix, meta)


def save_index(index, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    np.save(directory / "embeddings.npy", index.matrix)
    (directory / "passages.json").write_text(json.dumps(index.passages, ensure_ascii=False, indent=1), encoding="utf8")
    (directory / "index_meta.json").write_text(json.dumps(index.meta, indent=1), encoding="utf8")


def load_index(directory, expected):
    """Load a saved index; raise IndexMismatch if it differs from ``expected`` identity values."""
    directory = Path(directory)
    try:
        meta = json.loads((directory / "index_meta.json").read_text(encoding="utf8"))
        passages = json.loads((directory / "passages.json").read_text(encoding="utf8"))
        matrix = np.load(directory / "embeddings.npy")
    except (OSError, ValueError) as error:
        raise IndexMismatch(f"index files missing or unreadable: {error}") from error
    actual = dict(meta, n_passages=len(passages), embeddings_sha256=_matrix_hash(matrix))
    differing = [k for k in IDENTITY_KEYS if k in expected and actual.get(k) != expected[k]]
    if actual.get("n_passages") != meta.get("n_passages") or actual.get("embeddings_sha256") != meta.get("embeddings_sha256"):
        differing.append("files_changed_since_build")
    if differing:
        raise IndexMismatch(f"saved index does not match: {sorted(set(differing))}")
    return VectorIndex(passages, matrix, meta)


def load_or_build(directory, documents, collection_sha256, embed, count_tokens, embedding_model,
                  embedding_revision, chunk_tokenizer, max_tokens):
    """Reuse the saved index when it matches; otherwise rebuild and save. Returns ``(index, reused)``."""
    expected = {
        "schema_version": SCHEMA_VERSION, "collection_sha256": collection_sha256,
        "embedding_model": embedding_model, "embedding_revision": embedding_revision,
        "chunk_tokenizer": chunk_tokenizer, "max_tokens": max_tokens,
    }
    try:
        index = load_index(directory, expected)
        log.info("reused saved index (%d passages)", len(index.passages))
        return index, True
    except IndexMismatch as reason:
        log.info("building index: %s", reason)
    index = build_index(documents, collection_sha256, embed, count_tokens, embedding_model,
                        embedding_revision, chunk_tokenizer, max_tokens)
    save_index(index, directory)
    return index, False
