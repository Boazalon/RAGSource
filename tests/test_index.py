"""Offline tests for the vector index with a fake embedder (no model needed)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ragsource.index import IndexMismatch, build_index, load_index, load_or_build, save_index

DOCS = [
    {"doc_id": "D01", "source_url": "http://x/1",
     "text": "Title one\n\n## A\n\ncyclin kinase cell cycle control.\n\nsecond block about mitosis.\n"},
    {"doc_id": "D02", "source_url": "http://x/2",
     "text": "Title two\n\n## B\n\np53 activates p21 after dna damage.\n"},
]
VOCAB = ["cyclin", "kinase", "mitosis", "p53", "p21", "dna", "damage"]


class FakeEmbedder:
    """Bag-of-words over a tiny vocabulary, normalised; counts calls."""

    def __init__(self):
        self.calls = 0

    def __call__(self, texts):
        self.calls += 1
        out = np.zeros((len(texts), len(VOCAB)), dtype=np.float32)
        for i, text in enumerate(texts):
            for j, word in enumerate(VOCAB):
                out[i, j] = text.lower().count(word)
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


def words(text):
    return len(text.split())


ARGS = dict(count_tokens=words, embedding_model="fake", embedding_revision="r1", chunk_tokenizer="words", max_tokens=200)


class IndexTests(unittest.TestCase):
    def build(self, sha="c1", embed=None):
        return build_index(DOCS, sha, embed or FakeEmbedder(), **ARGS)

    def test_search_returns_best_passage_first_with_source_url(self):
        index = self.build()
        hit, score = index.search(FakeEmbedder()(["what does p53 do to p21"])[0], 1)[0]
        self.assertEqual(hit["id"], "D02-P1")
        self.assertEqual(hit["source_url"], "http://x/2")
        self.assertGreater(score, 0.5)

    def test_save_and_load_roundtrip(self):
        index = self.build()
        with tempfile.TemporaryDirectory() as d:
            save_index(index, d)
            loaded = load_index(d, {"collection_sha256": "c1", "embedding_model": "fake"})
        self.assertEqual(loaded.passages, index.passages)
        np.testing.assert_array_equal(loaded.matrix, index.matrix)

    def test_load_refuses_other_collection_or_model(self):
        with tempfile.TemporaryDirectory() as d:
            save_index(self.build(), d)
            with self.assertRaises(IndexMismatch):
                load_index(d, {"collection_sha256": "other"})
            with self.assertRaises(IndexMismatch):
                load_index(d, {"embedding_model": "another-model"})

    def test_load_refuses_tampered_embeddings_and_missing_files(self):
        with tempfile.TemporaryDirectory() as d:
            save_index(self.build(), d)
            matrix = np.load(Path(d) / "embeddings.npy")
            np.save(Path(d) / "embeddings.npy", matrix + 0.01)
            with self.assertRaises(IndexMismatch):
                load_index(d, {})
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(IndexMismatch):
                load_index(d, {})

    def test_load_or_build_reuses_saved_index_without_embedding_passages(self):
        with tempfile.TemporaryDirectory() as d:
            first = FakeEmbedder()
            _, reused = load_or_build(d, DOCS, "c1", first, **ARGS)
            self.assertFalse(reused)
            self.assertEqual(first.calls, 1)
            second = FakeEmbedder()
            index, reused = load_or_build(d, DOCS, "c1", second, **ARGS)
            self.assertTrue(reused)
            self.assertEqual(second.calls, 0)
            self.assertEqual(len(index.passages), 2)  # D01 blocks merge

    def test_load_or_build_rebuilds_when_collection_changes(self):
        with tempfile.TemporaryDirectory() as d:
            load_or_build(d, DOCS, "c1", FakeEmbedder(), **ARGS)
            embed = FakeEmbedder()
            _, reused = load_or_build(d, DOCS, "c2", embed, **ARGS)
            self.assertFalse(reused)
            self.assertEqual(embed.calls, 1)
            self.assertEqual(json.loads((Path(d) / "index_meta.json").read_text())["collection_sha256"], "c2")


if __name__ == "__main__":
    unittest.main()
