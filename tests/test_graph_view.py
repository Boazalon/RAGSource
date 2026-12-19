"""Inspection views: fixed small graph, no model."""
import unittest

from ragsource.graph_view import inspect_entity, show_passage

GRAPH = {"nodes": [{"id": "N1", "name": "cyclin D", "type": "protein", "aliases": ["cyclin D1"], "mentions": [{"passage_id": "P1", "quote": "q"}]},
                   {"id": "N2", "name": "RB", "type": "protein", "aliases": [], "mentions": []}],
         "edges": [{"id": "E1", "source": "N1", "relation": "phosphorylates", "target": "N2", "passage_ids": ["P1"],
                    "evidence": [{"passage_id": "P1", "quote": "cyclin D1 phosphorylates RB"}], "hedged": True}]}
PASSAGES = {"P1": {"id": "P1", "text": "stored text of P1", "source_url": "http://x/1"}}


class ViewTests(unittest.TestCase):
    def test_entity_view_shows_relation_quote_and_stored_passage(self):
        text = "\n".join(inspect_entity(GRAPH, PASSAGES, "CYCLIN d1"))
        self.assertIn("cyclin D -[phosphorylates]-> RB", text)
        self.assertIn("[qualified in the passage]", text)
        self.assertIn('[P1] "cyclin D1 phosphorylates RB"', text)
        self.assertIn("source passage [P1]: stored text of P1", text)

    def test_unknown_entity_is_reported(self):
        self.assertIn("No entity named", inspect_entity(GRAPH, PASSAGES, "zzz")[0])

    def test_passage_view_and_missing_passage(self):
        self.assertEqual(show_passage(PASSAGES, " p1 "), ["[P1] http://x/1", "stored text of P1"])
        self.assertIn("No stored passage", show_passage(PASSAGES, "P9")[0])


if __name__ == "__main__":
    unittest.main()
