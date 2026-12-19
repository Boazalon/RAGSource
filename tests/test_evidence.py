"""Offline tests for build_evidence: fake word counter, then the real Gemma tokenizer."""
import json
import unittest
from pathlib import Path

from ragsource.evidence import build_evidence, format_item

ROOT = Path(__file__).resolve().parent.parent


def words(text):
    return len(text.split())


def item(i, n_words):
    return {"id": f"D01-P{i}", "text": " ".join(["w"] * n_words), "source_url": "u"}


class BuildEvidenceTests(unittest.TestCase):
    def test_everything_fits_in_rank_order(self):
        items = [item(2, 3), item(1, 3)]
        ev = build_evidence(items, words, limit=100)
        self.assertEqual([i["id"] for i in ev.items], ["D01-P2", "D01-P1"])
        self.assertEqual(ev.skipped_ids, [])
        self.assertEqual(ev.tokens, words(ev.text))

    def test_count_includes_id_labels_and_separators(self):
        ev = build_evidence([item(1, 3)], words, limit=100)
        self.assertEqual(ev.text, format_item(item(1, 3)))
        self.assertEqual(ev.tokens, 4)  # "[D01-P1]" counts as a word plus 3 words

    def test_limit_is_inclusive(self):
        self.assertEqual(len(build_evidence([item(1, 3)], words, limit=4).items), 1)
        self.assertEqual(len(build_evidence([item(1, 3)], words, limit=3).items), 0)

    def test_oversized_item_is_skipped_and_a_later_smaller_one_is_used(self):
        ev = build_evidence([item(1, 3), item(2, 50), item(3, 2)], words, limit=10)
        self.assertEqual([i["id"] for i in ev.items], ["D01-P1", "D01-P3"])
        self.assertEqual(ev.skipped_ids, ["D01-P2"])
        self.assertLessEqual(ev.tokens, 10)

    def test_items_are_never_cut_and_text_stays_verbatim(self):
        items = [item(1, 4), item(2, 4)]
        ev = build_evidence(items, words, limit=6)
        self.assertEqual(len(ev.items), 1)
        self.assertIn(items[0]["text"], ev.text)

    def test_empty_input_and_zero_limit(self):
        self.assertEqual(build_evidence([], words).text, "")
        self.assertEqual(build_evidence([], words).tokens, 0)
        self.assertEqual(build_evidence([item(1, 1)], words, limit=0).items, [])


class RealTokenizerTests(unittest.TestCase):
    def test_all_118_passages_offered_still_end_within_2000_gemma_tokens(self):
        from ragsource.tokens import load_gemma_counter

        index = ROOT / "index" / "passages.json"
        if not index.exists():
            self.skipTest("index not built")
        try:
            count = load_gemma_counter()
        except Exception as error:
            self.skipTest(f"Gemma tokenizer not cached: {error}")
        passages = json.loads(index.read_text())
        ev = build_evidence(passages, count, limit=2000)
        self.assertLessEqual(count(ev.text), 2000)
        self.assertGreater(ev.tokens, 1800)  # the block is actually filled
        self.assertGreater(len(ev.skipped_ids), 0)  # the collection is larger than the allowance


if __name__ == "__main__":
    unittest.main()
