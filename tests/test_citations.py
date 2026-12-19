"""Offline unit tests for resolve_citations. Fixed local data, no network, no LLM."""
import unittest

from ragsource.citations import Citation, resolve_citations

EVIDENCE = [
    {"id": "D01-P1", "text": "Cyclin D binds CDK4.", "source_url": "https://example.org/d01"},
    {"id": "D02-P3", "text": "p21 inhibits CDK2.", "source_url": "https://example.org/d02"},
    {"id": "D05-P2", "text": "RB releases E2F when phosphorylated.", "source_url": "https://example.org/d05"},
]


class ValidCitationsTest(unittest.TestCase):
    def test_returns_exact_text_and_url_from_evidence(self):
        result = resolve_citations(["D02-P3"], EVIDENCE)
        self.assertEqual(
            result.citations,
            [Citation("D02-P3", "p21 inhibits CDK2.", "https://example.org/d02")],
        )

    def test_preserves_the_order_the_model_cited(self):
        result = resolve_citations(["D05-P2", "D01-P1"], EVIDENCE)
        self.assertEqual([c.passage_id for c in result.citations], ["D05-P2", "D01-P1"])

    def test_removes_duplicates_keeping_first_mention(self):
        result = resolve_citations(["D02-P3", "D01-P1", "D02-P3"], EVIDENCE)
        self.assertEqual([c.passage_id for c in result.citations], ["D02-P3", "D01-P1"])


if __name__ == "__main__":
    unittest.main()
