"""Offline tests for split_document: fixed inline text and a fake word counter."""
import json
import unittest
from pathlib import Path

from ragsource.passages import split_document

ROOT = Path(__file__).resolve().parent.parent


def words(text):
    """Fake tokenizer: one token per whitespace-separated word."""
    return len(text.split())


DOC = (
    "Title of the document\n\n\n"
    "## Intro\n\n"
    "One two three.\n\n"
    "Four five.\n\n"
    "## Methods\n\n"
    "Six seven eight nine.\n"
)


class SplitDocumentTests(unittest.TestCase):
    def test_title_and_headings_are_not_passages_and_set_section(self):
        passages = split_document(DOC, "D01", words, max_tokens=100)
        self.assertEqual([p.section for p in passages], ["Intro", "Methods"])
        for p in passages:
            self.assertNotIn("Title of the document", p.text)
            self.assertNotIn("##", p.text)

    def test_offsets_slice_the_source_exactly(self):
        for p in split_document(DOC, "D01", words, max_tokens=100):
            self.assertEqual(DOC[p.start:p.end], p.text)

    def test_ids_are_sequential_prefixed_and_deterministic(self):
        first = split_document(DOC, "D05", words, max_tokens=3)
        again = split_document(DOC, "D05", words, max_tokens=3)
        self.assertEqual(first, again)
        self.assertEqual([p.id for p in first], [f"D05-P{n}" for n in range(1, len(first) + 1)])

    def test_short_paragraphs_merge_within_a_section_up_to_the_limit(self):
        passages = split_document(DOC, "D01", words, max_tokens=100)
        self.assertEqual(passages[0].text, "One two three.\n\nFour five.")

    def test_no_merge_across_sections_even_when_it_would_fit(self):
        passages = split_document(DOC, "D01", words, max_tokens=100)
        self.assertEqual(len(passages), 2)
        self.assertEqual(passages[1].text, "Six seven eight nine.")

    def test_merge_stops_at_the_token_limit(self):
        passages = split_document(DOC, "D01", words, max_tokens=4)
        self.assertEqual([p.text for p in passages][:2], ["One two three.", "Four five."])
        self.assertTrue(all(words(p.text) <= 4 for p in passages))

    def test_oversized_paragraph_is_cut_at_sentence_boundaries(self):
        text = "T\n\nAlpha beta gamma. Delta epsilon zeta. Eta theta iota.\n"
        passages = split_document(text, "D01", words, max_tokens=6)
        self.assertEqual(
            [p.text for p in passages],
            ["Alpha beta gamma. Delta epsilon zeta.", "Eta theta iota."],
        )
        self.assertTrue(all(text[p.start:p.end] == p.text for p in passages))

    def test_oversized_sentence_is_cut_at_words_and_loses_nothing(self):
        sentence = " ".join(f"w{i}" for i in range(25))
        text = f"T\n\n{sentence}\n"
        passages = split_document(text, "D01", words, max_tokens=10)
        self.assertEqual([words(p.text) for p in passages], [10, 10, 5])
        self.assertEqual(" ".join(p.text for p in passages), sentence)
        self.assertTrue(all(text[p.start:p.end] == p.text for p in passages))

    def test_empty_and_title_only_documents_give_no_passages(self):
        self.assertEqual(split_document("", "D01", words), [])
        self.assertEqual(split_document("Only a title\n", "D01", words), [])
        self.assertEqual(split_document("Title\n\n## Heading only\n", "D01", words), [])


class RealCollectionTests(unittest.TestCase):
    """Real documents and the real cached tokenizer (still offline); skipped if not cached."""

    @classmethod
    def setUpClass(cls):
        try:
            from ragsource.tokens import load_counter

            cls.count = staticmethod(load_counter())
        except Exception as error:  # tokenizer not cached or tokenizers not installed
            raise unittest.SkipTest(f"MiniLM tokenizer unavailable: {error}")
        manifest = json.loads((ROOT / "data" / "manifest.json").read_text())
        cls.docs = {}
        for doc in manifest["documents"]:
            path = ROOT / "data" / "docs" / f"{doc['doc_id']}.txt"
            cls.docs[doc["doc_id"]] = path.read_text()

    def test_every_passage_is_within_the_limit_with_exact_offsets_and_unique_ids(self):
        ids = set()
        for doc_id, text in self.docs.items():
            passages = split_document(text, doc_id, self.count, max_tokens=200)
            self.assertGreater(len(passages), 0, doc_id)
            for p in passages:
                self.assertLessEqual(self.count(p.text), 200, p.id)
                self.assertEqual(text[p.start:p.end], p.text, p.id)
                self.assertNotIn(p.id, ids)
                ids.add(p.id)

    def test_counter_does_not_stop_at_128_tokens(self):
        self.assertGreater(self.count("cyclin " * 300), 300)

    def test_counter_does_not_pad_short_texts_to_128(self):
        self.assertLess(self.count("p53 binds DNA."), 20)


if __name__ == "__main__":
    unittest.main()
