"""Offline tests for batching, merging and persistence of the graph (fixed data, no model).
Written together with the code, so these are ordinary unit tests, not a TDD cycle."""
import tempfile
import unittest
from pathlib import Path

from ragsource.graph import GraphMismatch, load_graph, merge_extractions, plan_batches, save_graph


def ent(name, kind="protein", aliases=(), quote="q"):
    return {"name": name, "type": kind, "aliases": list(aliases), "quote": quote}


def rel(src, label, dst, quote="r"):
    return {"source": src, "relation": label, "target": dst, "quote": quote}


EXTRACTIONS = {
    "D03-P14": {"entities": [ent("SV40 large T antigen", aliases=["large T antigen"]), ent("p53")],
                "relations": [rel("SV40 large T antigen", "binds to", "p53", "q1")]},
    "D04-P10": {"entities": [ent("large T antigen"), ent("RB"), ent("p53", "other")],
                "relations": [rel("large T antigen", "forms complexes with", "RB", "q2"),
                              rel("large T antigen", "Binds to", "p53", "q3")]},
}


class BatchTests(unittest.TestCase):
    def test_batches_never_cross_documents_and_respect_size(self):
        ids = [("D01", 4), ("D02", 2)]
        passages = [{"id": f"{d}-P{i}", "doc_id": d} for d, n in ids for i in range(1, n + 1)]
        sizes = [[p["id"] for p in b] for b in plan_batches(passages, 3)]
        self.assertEqual(sizes, [["D01-P1", "D01-P2", "D01-P3"], ["D01-P4"], ["D02-P1", "D02-P2"]])


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.graph = merge_extractions(EXTRACTIONS)
        self.by_name = {n["name"]: n for n in self.graph["nodes"]}

    def test_shared_alias_merges_mentions_from_two_passages(self):
        node = self.by_name["SV40 large T antigen"]
        self.assertEqual({m["passage_id"] for m in node["mentions"]}, {"D03-P14", "D04-P10"})
        self.assertNotIn("large T antigen", self.by_name)

    def test_same_relation_from_two_passages_is_one_edge_with_both_sources(self):
        binds = [e for e in self.graph["edges"] if e["relation"].casefold() == "binds to"]
        self.assertEqual(len(binds), 1)
        self.assertEqual(binds[0]["passage_ids"], ["D03-P14", "D04-P10"])
        self.assertEqual({x["quote"] for x in binds[0]["evidence"]}, {"q1", "q3"})

    def test_type_other_merges_with_a_typed_node_and_does_not_override_it(self):
        self.assertEqual(self.by_name["p53"]["type"], "protein")
        self.assertEqual(sum(n["name"] == "p53" for n in self.graph["nodes"]), 1)

    def test_incompatible_types_stay_separate(self):
        graph = merge_extractions({"A-P1": {"entities": [ent("RB", "protein")], "relations": []},
                                   "B-P1": {"entities": [ent("RB", "gene")], "relations": []}})
        self.assertEqual(len(graph["nodes"]), 2)

    def test_output_is_deterministic(self):
        self.assertEqual(merge_extractions(EXTRACTIONS), merge_extractions(dict(reversed(list(EXTRACTIONS.items())))))

    def test_self_loops_are_dropped_and_counted(self):
        graph = merge_extractions({"A-P1": {"entities": [ent("X", aliases=["Y"]), ent("Y")],
                                            "relations": [rel("X", "is", "Y")]}})
        self.assertEqual((graph["edges"], graph["dropped_self_loops"]), ([], 1))


class PersistenceTests(unittest.TestCase):
    def test_roundtrip_and_mismatch_is_refused(self):
        graph = merge_extractions(EXTRACTIONS)
        meta = {"collection_sha256": "abc", "model": "m", "prompt_sha256": "p", "n_passages_extracted": 2}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "graph.json"
            save_graph(path, graph, meta)
            loaded = load_graph(path, meta)
            self.assertEqual(loaded["nodes"], graph["nodes"])
            self.assertEqual(loaded["meta"]["n_edges"], len(graph["edges"]))
            with self.assertRaises(GraphMismatch):
                load_graph(path, {**meta, "collection_sha256": "other"})
            with self.assertRaises(GraphMismatch):
                load_graph(Path(folder) / "missing.json", meta)


if __name__ == "__main__":
    unittest.main()
