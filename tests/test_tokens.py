"""Token counters: real cached tokenizers, offline; skipped when a tokenizer is not cached."""
import unittest

from ragsource.tokens import load_counter, load_gemma_counter


class CounterTests(unittest.TestCase):
    def check(self, loader):
        try:
            count = loader()
        except Exception as error:
            self.skipTest(f"tokenizer not cached: {error}")
        self.assertLess(count("p53 binds DNA."), 20)  # no padding
        self.assertGreater(count("cyclin " * 300), 300)  # no truncation
        self.assertEqual(count(""), 0)

    def test_minilm_counter(self):
        self.check(load_counter)

    def test_gemma_counter(self):
        self.check(load_gemma_counter)


if __name__ == "__main__":
    unittest.main()
