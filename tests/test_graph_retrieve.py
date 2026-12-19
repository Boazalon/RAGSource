"""GraphRAG retrieval tests: tiny fixed index and graph, a fake embedder, no model, no network."""
import unittest

import numpy as np

from ragsource.evidence import build_evidence, format_item
from ragsource.graph_retrieve import GraphRetriever
from ragsource.index import VectorIndex

# Four passages in a 4-dimensional toy space; the question is close to P1 and P2 but not to P3.
VECTORS = {"P1": [1, 0, 0, 0], "P2": [0.9, 0.3, 0, 0], "P3": [0, 0, 1, 0], "P4": [0.2, 0.2, 0.2, 0.9]}
QUESTION = "How does cyclin D act on RB?"
TEXT = {k: f"stored text of {k}" for k in VECTORS}


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / np.linalg.norm(v)


class FakeEmbed:
    """Maps known strings to fixed vectors; unknown strings get a vector orthogonal to everything used."""
    table = {QUESTION: [1, 0.1, 0, 0], "cyclin D": [0.2, 0.2, 0.9, 0], "cyclin D1": [0.2, 0.2, 0.9, 0], "RB": [0, 0, 0.1, 1], "p53": [0, 1, 0, 0]}

    def __call__(self, texts):
        return np.stack([unit(self.table.get(t, [0, 0, 0, 0.01]) if t in self.table else [0.01, 0.01, 0.01, 1e-3])
                         for t in texts])


def make_index():
    passages = [{"id": k, "doc_id": "D0" + k[1], "text": TEXT[k], "source_url": f"http://x/{k}", "section": "s"} for k in VECTORS]
    return VectorIndex(passages, np.stack([unit(v) for v in VECTORS.values()]), {})


def node(i, name, aliases=()):
    return {"id": i, "name": name, "type": "protein", "aliases": list(aliases), "mentions": []}


GRAPH = {
    "nodes": [node("N1", "cyclin D", ["cyclin D1"]), node("N2", "RB"), node("N3", "p53")],
    "edges": [
        {"id": "E1", "source": "N1", "relation": "phosphorylates", "target": "N2", "passage_ids": ["P3"],
         "evidence": [{"passage_id": "P3", "quote": "q"}], "hedged": False},
        {"id": "E2", "source": "N3", "relation": "activates", "target": "N2", "passage_ids": ["P4"],
         "evidence": [{"passage_id": "P4", "quote": "q"}], "hedged": False},
    ],
}


def make(**options):
    options.setdefault("semantic_threshold", 0.9)  # the toy vectors are not meant to exercise semantic linking
    return GraphRetriever(make_index(), GRAPH, FakeEmbed(), k=4, relation_weight=1.0, **options)


class EntityLinkingTests(unittest.TestCase):
    def test_whole_token_name_or_alias_in_the_question_links_the_node(self):
        retriever = make()
        retriever("Does cyclin D1 matter for RB?")
        self.assertEqual({s["node"] for s in retriever.last_trace["seeds"]}, {"N1", "N2"})

    def test_a_name_inside_a_longer_token_does_not_link(self):
        retriever = make()
        retriever("What does RB1 do?")
        self.assertNotIn("N2", {s["node"] for s in retriever.last_trace["seeds"] if s["how"] == "name"})

    def test_a_question_without_entities_falls_back_to_the_vector_ranking(self):
        retriever = make(semantic_threshold=2.0)  # nothing can pass the semantic test
        ranked = [p["id"] for p in retriever("unrelated words")]
        plain = [p["id"] for p, _ in make_index().search(FakeEmbed()(["unrelated words"])[0], 4)]
        self.assertEqual(ranked, plain)
        self.assertEqual(retriever.last_trace["seeds"], [])


class SemanticLinkingTests(unittest.TestCase):
    def test_a_name_close_to_the_question_in_embedding_space_links_without_a_literal_match(self):
        table = dict(FakeEmbed.table, **{"which kinase partner is involved": [0.0, 1.0, 0.05, 0]})
        embed = lambda texts: np.stack([unit(table.get(t, [0.01, 0.01, 0.01, 1e-3])) for t in texts])
        retriever = GraphRetriever(make_index(), GRAPH, embed, k=4, relation_weight=1.0, semantic_threshold=0.8)
        retriever("which kinase partner is involved")
        seeds = retriever.last_trace["seeds"]
        self.assertEqual([(s["node"], s["how"]) for s in seeds], [("N3", "semantic")])


class RelationInfluenceTests(unittest.TestCase):
    def test_a_relation_promotes_a_passage_the_vector_search_ranks_last(self):
        plain = [p["id"] for p, _ in make_index().search(FakeEmbed()([QUESTION])[0], 4)]
        self.assertEqual(plain[-1], "P3")
        retriever = make()
        ranked = [p["id"] for p in retriever(QUESTION)]
        self.assertEqual(ranked[0], "P3")
        self.assertIn("P3", retriever.last_trace["promoted"])

    def test_the_item_carries_the_relation_as_a_label_but_keeps_the_stored_text(self):
        item = next(p for p in make()(QUESTION) if p["id"] == "P3")
        self.assertEqual(item["text"], TEXT["P3"])
        self.assertIn("cyclin D -[phosphorylates]-> RB", item["label"])
        self.assertEqual([r["edge_id"] for r in item["relations"]], ["E1"])

    def test_a_relation_is_attached_only_to_passages_that_support_it(self):
        items = {p["id"]: p for p in make()(QUESTION)}
        self.assertFalse(items["P1"].get("relations"))
        self.assertFalse(items["P2"].get("relations"))

    def test_without_relations_for_the_question_the_ranking_is_not_changed(self):
        retriever = make()
        ranked = [p["id"] for p in retriever("Tell me about p53")]
        self.assertEqual(retriever.last_trace["seeds"][0]["node"], "N3")
        self.assertEqual(ranked[0], "P4")  # supported by E2, p53's only edge


class EvidenceFormatTests(unittest.TestCase):
    def test_label_is_counted_inside_the_evidence_block(self):
        items = make()(QUESTION)
        words = lambda text: len(text.split())
        block = build_evidence(items, words, limit=10_000)
        self.assertIn("cyclin D -[phosphorylates]-> RB", block.text)
        self.assertEqual(block.tokens, words(block.text))
        plain = build_evidence([{k: v for k, v in i.items() if k != "label"} for i in items], words, limit=10_000)
        self.assertGreater(block.tokens, plain.tokens)

    def test_item_without_a_label_is_formatted_as_before(self):
        self.assertEqual(format_item({"id": "P1", "text": "t"}), "[P1] t")


if __name__ == "__main__":
    unittest.main()
