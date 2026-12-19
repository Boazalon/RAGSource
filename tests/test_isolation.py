"""Expected answers must never reach indexes or prompts (D-005): static and data checks."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ExpectedAnswerIsolationTests(unittest.TestCase):
    def test_application_code_never_reads_expected_answer_files(self):
        for path in (ROOT / "ragsource").glob("*.py"):
            self.assertNotIn("expected_answers", path.read_text(), path.name)

    def test_no_expected_answer_text_inside_the_collection(self):
        corpus = "".join(p.read_text() for p in (ROOT / "data" / "docs").glob("*.txt"))
        for name in ("eval_expected_answers.json", "dev_expected_answers.json"):
            for answer in json.loads((ROOT / "eval" / name).read_text())["answers"]:
                self.assertNotIn(answer["expected_answer"], corpus, answer["id"])

    def test_saved_index_does_not_contain_expected_answers_if_present(self):
        path = ROOT / "index" / "passages.json"
        if not path.exists():
            self.skipTest("index not built")
        saved = path.read_text()
        for answer in json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text())["answers"]:
            self.assertNotIn(answer["expected_answer"], saved, answer["id"])


if __name__ == "__main__":
    unittest.main()
