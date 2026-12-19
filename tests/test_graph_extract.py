"""Offline checks of the extraction validator (fixed text, no model). Written after the code:
these are ordinary unit tests, not a TDD cycle."""
import unittest

from ragsource.graph_extract import ExtractionFormatError, parse_json, validate_extraction

TEXTS = {"A-P1": "The large T antigen binds to p53. It then\nblocks transcription.", "B-P1": "RB binds E2F."}


def block(pid, entities=(), relations=()):
    return {"passage_id": pid, "entities": list(entities), "relations": list(relations)}


def ent(name, quote, kind="protein"):
    return {"name": name, "type": kind, "quote": quote}


def rel(src, r, dst, quote):
    return {"source": src, "relation": r, "target": dst, "quote": quote}


GOOD = block("A-P1",
             [ent("large T antigen", "large T antigen binds to p53"), ent("p53", "binds to p53")],
             [rel("large T antigen", "binds", "p53", "large T antigen binds to p53")])


class ValidateTests(unittest.TestCase):
    def run_one(self, *blocks):
        return validate_extraction({"passages": list(blocks)}, TEXTS)

    def test_supported_items_are_accepted(self):
        report = self.run_one(GOOD)
        self.assertEqual(len(report.accepted["A-P1"].entities), 2)
        self.assertEqual(len(report.accepted["A-P1"].relations), 1)
        self.assertEqual(report.rejected, [])
        self.assertEqual(report.missing_passages, ["B-P1"])

    def test_unknown_passage_id_rejected(self):
        report = self.run_one(block("Z-P9", [ent("p53", "p53")]))
        self.assertNotIn("Z-P9", report.accepted)
        self.assertEqual(report.rejected[0]["kind"], "passage")

    def test_quote_must_be_verbatim(self):
        report = self.run_one(block("A-P1", [ent("p53", "binds firmly to p53")]))
        self.assertEqual(report.accepted["A-P1"].entities, [])
        self.assertIn("verbatim", report.rejected[0]["reason"])

    def test_quote_may_span_a_line_break(self):
        report = self.run_one(block("A-P1", [ent("transcription", "then blocks transcription", "process")]))
        self.assertEqual(len(report.accepted["A-P1"].entities), 1)

    def test_relation_needs_accepted_entities(self):
        report = self.run_one(block("A-P1", [ent("p53", "binds to p53")],
                                    [rel("large T antigen", "binds", "p53", "large T antigen binds to p53")]))
        self.assertEqual(report.accepted["A-P1"].relations, [])
        self.assertIn("not an accepted entity", report.rejected[0]["reason"])

    def test_relation_quote_must_contain_both_names(self):
        report = self.run_one(block("A-P1", [ent("large T antigen", "large T antigen"), ent("p53", "p53")],
                                    [rel("large T antigen", "binds", "p53", "large T antigen")]))
        self.assertEqual(report.accepted["A-P1"].relations, [])

    def test_quote_from_another_passage_is_rejected(self):
        report = self.run_one(block("A-P1", [ent("RB", "RB binds E2F")]))
        self.assertEqual(report.accepted["A-P1"].entities, [])

    def test_unknown_entity_type_rejected(self):
        report = self.run_one(block("A-P1", [ent("p53", "binds to p53", "banana")]))
        self.assertIn("type", report.rejected[0]["reason"])

    def test_top_level_shape_is_enforced(self):
        with self.assertRaises(ExtractionFormatError):
            parse_json('{"entities": []}')
        with self.assertRaises(ExtractionFormatError):
            parse_json("not json")


if __name__ == "__main__":
    unittest.main()
