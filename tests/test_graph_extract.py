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
        self.assertIn("accepted entity", report.rejected[0]["reason"])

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


# Fixtures: sentences copied from stored passages D03-P14, D07-P9 and D04-P10 (corrections after the pilot).
REAL = {
    "D03-P14": "The large T antigen also binds to p53, interfering with transcription. "
               "At that time, the SV40 large T antigen enters the host cell nucleus.",
    "D07-P9": "The SAC inhibits APC/C Cdc20 activation by forming a diffusible Mitotic Checkpoint Complex (MCC), "
              "composed of the proteins Mad2, Bub3, BubR1, and Cdc20 itself, in which Cdc20 is restrained from "
              "activating APC/C. MCC forms at unattached kinetochores. MCC formation requires the action of "
              "crucial SAC kinases like Plk1, Aurora B, and Mps1.",
    "D04-P10": "RB function can be abrogated by viral oncoproteins. Mutations of the RB1 gene also matter.",
}


def alias_ent(name, quote, aliases=(), kind="protein"):
    return {"name": name, "type": kind, "quote": quote, "aliases": list(aliases)}


class AliasRegressionTests(unittest.TestCase):
    def check(self, pid, entities, relations):
        return validate_extraction({"passages": [block(pid, entities, relations)]}, REAL)

    def test_true_relation_accepted_through_a_validated_alias(self):
        # Wrongly rejected in the pilot: full name in the relation, shorter form in the quote.
        report = self.check(
            "D03-P14",
            [alias_ent("SV40 large T antigen", "the SV40 large T antigen enters", ["large T antigen"]),
             alias_ent("p53", "binds to p53")],
            [rel("SV40 large T antigen", "binds to", "p53", "large T antigen also binds to p53")])
        graph = report.accepted["D03-P14"]
        self.assertEqual([(r["source"], r["target"]) for r in graph.relations], [("SV40 large T antigen", "p53")])
        self.assertEqual(report.rejected, [])

    def test_abbreviation_alias_accepted(self):
        report = self.check(
            "D07-P9",
            [alias_ent("Mitotic Checkpoint Complex (MCC)", "Mitotic Checkpoint Complex (MCC)", ["MCC"], "complex"),
             alias_ent("kinetochores", "unattached kinetochores", [], "structure")],
            [rel("Mitotic Checkpoint Complex (MCC)", "forms at", "kinetochores", "MCC forms at unattached kinetochores")])
        self.assertEqual(len(report.accepted["D07-P9"].relations), 1)

    def test_alias_must_occur_in_the_passage(self):
        report = self.check(
            "D03-P14",
            [alias_ent("p53", "binds to p53", ["tumour protein 53"]),
             alias_ent("SV40 large T antigen", "the SV40 large T antigen enters", [])],
            [rel("SV40 large T antigen", "binds to", "tumour protein 53", "large T antigen also binds to p53")])
        self.assertEqual(report.accepted["D03-P14"].relations, [])
        self.assertTrue(any(x["kind"] == "alias" for x in report.rejected))

    def test_alias_claimed_by_two_entities_is_rejected(self):
        report = self.check(
            "D07-P9",
            [alias_ent("Cdc20", "and Cdc20 itself", ["APC/C"]), alias_ent("APC/C", "activating APC/C", [])],
            [])
        self.assertEqual(report.accepted["D07-P9"].entities[0]["aliases"], [])
        self.assertTrue(any(x["kind"] == "alias" for x in report.rejected))

    def test_alias_does_not_match_inside_a_longer_token(self):
        # "RB" must not be found inside "RB1" (arbitrary substring matching is not allowed).
        report = self.check(
            "D04-P10",
            [alias_ent("RB1 gene", "the RB1 gene", ["RB"], "gene"), alias_ent("viral oncoproteins", "viral oncoproteins", [])],
            [rel("RB", "is mutated by", "viral oncoproteins", "Mutations of the RB1 gene")])
        self.assertEqual(report.accepted["D04-P10"].relations, [])


class NegationRegressionTests(unittest.TestCase):
    QUOTE = "Cdc20 is restrained from activating APC/C"

    def run_with(self, label):
        return validate_extraction({"passages": [block(
            "D07-P9", [alias_ent("Cdc20", "Cdc20 is restrained", []), alias_ent("APC/C", "activating APC/C", [])],
            [rel("Cdc20", label, "APC/C", self.QUOTE)])]}, REAL)

    def test_misleading_relation_that_drops_a_restraint_is_rejected(self):
        # The pilot accepted Cdc20 -- activating -> APC/C although the passage says the opposite.
        report = self.run_with("activating")
        self.assertEqual(report.accepted["D07-P9"].relations, [])
        self.assertIn("negation", report.rejected[0]["reason"])

    def test_relation_that_keeps_the_restraint_is_accepted(self):
        report = self.run_with("is restrained from activating")
        self.assertEqual(len(report.accepted["D07-P9"].relations), 1)

    def test_active_inhibition_with_matching_label_is_accepted(self):
        report = validate_extraction({"passages": [block(
            "D07-P9", [alias_ent("SAC", "The SAC inhibits", []), alias_ent("APC/C Cdc20", "APC/C Cdc20 activation", [])],
            [rel("SAC", "inhibits", "APC/C Cdc20", "The SAC inhibits APC/C Cdc20 activation")])]}, REAL)
        self.assertEqual(len(report.accepted["D07-P9"].relations), 1)


MCC = alias_ent("Mitotic Checkpoint Complex (MCC)", "Mitotic Checkpoint Complex (MCC)", ["MCC"], "complex")
PLK1 = alias_ent("Plk1", "kinases like Plk1")
REQ_QUOTE = "MCC formation requires the action of crucial SAC kinases like Plk1"


class DirectionRegressionTests(unittest.TestCase):
    """Conservative direction check: only an active label whose verb appears unchanged and active in the quote."""

    def check(self, source, label, target, quote=REQ_QUOTE):
        return validate_extraction({"passages": [block("D07-P9", [MCC, PLK1], [rel(source, label, target, quote)])]},
                                   REAL).accepted["D07-P9"].relations, None

    def test_reversed_active_relation_is_rejected(self):
        # Pilot 2 accepted "Plk1 requires MCC"; the passage says MCC formation requires Plk1.
        report = validate_extraction({"passages": [block("D07-P9", [MCC, PLK1], [rel("Plk1", "requires", "MCC", REQ_QUOTE)])]}, REAL)
        self.assertEqual(report.accepted["D07-P9"].relations, [])
        self.assertIn("direction", report.rejected[0]["reason"])

    def test_correct_active_direction_is_accepted(self):
        relations, _ = self.check("MCC", "requires", "Plk1")
        self.assertEqual(len(relations), 1)

    def test_passive_label_is_not_judged(self):
        relations, _ = self.check("Plk1", "is required for", "MCC")
        self.assertEqual(len(relations), 1)

    def test_verb_in_a_different_form_is_not_judged(self):
        # "abrogated" in the quote is passive; the active label "abrogate" with the agent as source is right.
        report = validate_extraction({"passages": [block(
            "D04-P10", [alias_ent("RB function", "RB function can be abrogated", []),
                        alias_ent("viral oncoproteins", "viral oncoproteins", [])],
            [rel("viral oncoproteins", "abrogate", "RB function", "RB function can be abrogated by viral oncoproteins")])]}, REAL)
        self.assertEqual(len(report.accepted["D04-P10"].relations), 1)


class QualifierTests(unittest.TestCase):
    QUOTE = "RB function can be abrogated by viral oncoproteins"

    def run_with(self, label):
        return validate_extraction({"passages": [block(
            "D04-P10", [alias_ent("RB function", "RB function can be abrogated", []),
                        alias_ent("viral oncoproteins", "viral oncoproteins", [])],
            [rel("viral oncoproteins", label, "RB function", self.QUOTE)])]}, REAL).accepted["D04-P10"].relations

    def test_relation_with_a_dropped_hedge_is_kept_but_flagged(self):
        self.assertTrue(self.run_with("abrogate")[0]["hedged"])

    def test_relation_whose_label_keeps_the_hedge_is_not_flagged(self):
        self.assertFalse(self.run_with("can abrogate")[0]["hedged"])


if __name__ == "__main__":
    unittest.main()
