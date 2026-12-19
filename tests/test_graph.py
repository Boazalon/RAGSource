"""Offline tests for batching, merging and persistence of the graph (fixed data, no model).
Written together with the code, so these are ordinary unit tests, not a TDD cycle."""
import tempfile
import unittest
from pathlib import Path

from ragsource.graph import (GraphMismatch, apply_exclusions, load_graph, merge_extractions, plan_batches,
                             save_graph)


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

    def test_alias_is_not_used_to_merge_across_documents(self):
        # D03 lists "large T antigen" as an alias of the SV40 protein; D04 uses the same words for another protein.
        self.assertIn("SV40 large T antigen", self.by_name)
        self.assertIn("large T antigen", self.by_name)
        self.assertEqual({m["passage_id"] for m in self.by_name["SV40 large T antigen"]["mentions"]}, {"D03-P14"})
        self.assertEqual(len(self.graph["skipped_alias_merges"]), 1)
        self.assertEqual(self.graph["skipped_alias_merges"][0]["key"], "largetantigen")

    def test_alias_merges_mentions_inside_one_document(self):
        graph = merge_extractions({
            "D07-P5": {"entities": [ent("Mitotic Checkpoint Complex (MCC)", "complex", ["MCC"])], "relations": []},
            "D07-P9": {"entities": [ent("MCC", "complex")], "relations": []}})
        self.assertEqual(len(graph["nodes"]), 1)
        self.assertEqual(len(graph["nodes"][0]["mentions"]), 2)

    def test_identical_names_merge_across_documents(self):
        graph = merge_extractions({"D03-P1": {"entities": [ent("p21")], "relations": []},
                                   "D05-P2": {"entities": [ent("P21")], "relations": []}})
        self.assertEqual(len(graph["nodes"]), 1)

    def test_same_relation_from_two_passages_is_one_edge_with_both_sources(self):
        graph = merge_extractions({
            "D03-P1": {"entities": [ent("A"), ent("B")], "relations": [rel("A", "binds to", "B", "q1")]},
            "D05-P2": {"entities": [ent("a"), ent("b")], "relations": [rel("a", "Binds to", "b", "q3")]}})
        self.assertEqual(len(graph["edges"]), 1)
        self.assertEqual(graph["edges"][0]["passage_ids"], ["D03-P1", "D05-P2"])
        self.assertEqual({x["quote"] for x in graph["edges"][0]["evidence"]}, {"q1", "q3"})

    def test_type_other_merges_with_a_typed_node_and_does_not_override_it(self):
        self.assertEqual(self.by_name["p53"]["type"], "protein")
        self.assertEqual(sum(n["name"] == "p53" for n in self.graph["nodes"]), 1)

    def test_incompatible_types_stay_separate(self):
        graph = merge_extractions({"A-P1": {"entities": [ent("RB", "protein")], "relations": []},
                                   "B-P1": {"entities": [ent("RB", "gene")], "relations": []}})
        self.assertEqual(len(graph["nodes"]), 2)

    def test_output_is_deterministic(self):
        self.assertEqual(merge_extractions(EXTRACTIONS), merge_extractions(dict(reversed(list(EXTRACTIONS.items())))))

    def test_aliases_that_differ_only_in_case_have_a_fixed_order(self):
        # Found by the persistence check: sorting by casefold alone left ties in set-iteration order.
        graph = merge_extractions({"D01-P1": {"entities": [ent("cyclin-dependent kinases", aliases=["cdk", "Cdk", "CDK"])],
                                              "relations": []}})
        self.assertEqual(graph["nodes"][0]["aliases"], ["CDK", "Cdk", "cdk"])

    def test_self_loops_are_dropped_and_counted(self):
        graph = merge_extractions({"A-P1": {"entities": [ent("X", aliases=["Y"]), ent("Y")],
                                            "relations": [rel("X", "is", "Y")]}})
        self.assertEqual((graph["edges"], graph["dropped_self_loops"]), ([], 1))


class ExclusionTests(unittest.TestCase):
    DATA = {"D07-P9": {"entities": [ent("Plk1"), ent("MCC", "complex")],
                       "relations": [rel("Plk1", "requires", "MCC"), rel("MCC", "requires", "Plk1")]}}

    def test_excluded_relation_is_dropped_and_others_kept(self):
        filtered, unmatched = apply_exclusions(
            self.DATA, [{"passage_id": "D07-P9", "source": "plk1", "relation": "Requires", "target": "MCC", "reason": "x"}])
        self.assertEqual([(r["source"], r["target"]) for r in filtered["D07-P9"]["relations"]], [("MCC", "Plk1")])
        self.assertEqual(unmatched, [])
        self.assertEqual(len(self.DATA["D07-P9"]["relations"]), 2)  # the input is not modified

    def test_exclusion_that_matches_nothing_is_reported(self):
        _, unmatched = apply_exclusions(self.DATA, [{"passage_id": "D07-P9", "source": "A", "relation": "b", "target": "C"}])
        self.assertEqual(len(unmatched), 1)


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
