"""CLI session tests: scripted input, fake engine, no model and no network."""
import unittest

from ragsource.citations import Citation
from ragsource.answer import AnswerResult
from ragsource.cli import Session
from ragsource.llm import LLMError


def result(verified=True, answer="p21 inhibits CDK.", unknown=()):
    return AnswerResult(
        question="q", status="answered", answer=answer,
        citations=[Citation("D04-P1", "stored text", "http://x/4")] if verified else [],
        unknown_ids=list(unknown), verified=verified,
        note="all cited IDs resolved" if verified else "UNVERIFIED: model cited unknown IDs",
        evidence_tokens=1900, evidence_limit=2000, tokenizer="Gemma 4 tokenizer", model="m", model_calls=1,
        elapsed_seconds=1.2)


def make(inputs, engine):
    feed, out = iter(inputs), []

    def read(prompt):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError

    return Session({"rag": (engine, {"model": "google/gemma-4-31b-it:free"})}, read, out.append), out


class SessionTests(unittest.TestCase):
    def test_several_questions_in_one_session_then_exit(self):
        asked = []

        def engine(question, progress):
            asked.append(question)
            progress("asking the model")
            return result()

        session, out = make(["rag", "first?", "second?", "exit"], engine)
        session.run()
        self.assertEqual(asked, ["first?", "second?"])
        text = "\n".join(out)
        self.assertIn("ordinary RAG", text)
        self.assertIn("google/gemma-4-31b-it:free", text)
        self.assertIn("... asking the model", text)
        self.assertIn("[D04-P1] http://x/4", text)
        self.assertIn('"stored text"', text)
        self.assertIn("1900/2000 tokens", text)
        self.assertEqual(out[-1], "Bye.")

    def test_unverified_answer_is_never_shown_as_verified(self):
        session, out = make(["rag", "q?", "exit"], lambda q, p: result(verified=False, unknown=["D99-P9"]))
        session.run()
        text = "\n".join(out)
        self.assertIn("[UNVERIFIED]", text)
        self.assertNotIn("VERIFIED CITATIONS", text)
        self.assertIn("Rejected IDs", text)
        self.assertIn("D99-P9", text)

    def test_graph_is_refused_until_implemented_and_asks_again(self):
        session, out = make(["graph", "rag", "exit"], lambda q, p: result())
        session.run()
        self.assertTrue(any("GraphRAG is not implemented" in line for line in out))
        self.assertTrue(any("Method: ordinary RAG" in line for line in out))

    def test_failed_model_call_does_not_end_the_session(self):
        calls = []

        def engine(question, progress):
            calls.append(question)
            if question == "bad":
                raise LLMError("status=429")
            return result()

        session, out = make(["rag", "bad", "good", "exit"], engine)
        session.run()
        self.assertEqual(calls, ["bad", "good"])
        self.assertTrue(any("The model call failed" in line for line in out))
        self.assertTrue(any("VERIFIED CITATIONS" in line for line in out))

    def test_empty_lines_are_ignored_and_eof_ends_cleanly(self):
        asked = []
        session, out = make(["rag", "", "   ", "only?"], lambda q, p: asked.append(q) or result())
        session.run()
        self.assertEqual(asked, ["only?"])
        self.assertEqual(out[-1], "Bye.")

    def test_method_can_be_preselected_and_exit_at_method_prompt(self):
        session, _ = make(["exit"], lambda q, p: result())
        session.run()  # exits at the method prompt without error
        session, out = make(["x?", "exit"], lambda q, p: result())
        session.run(method="rag")
        self.assertTrue(any("VERIFIED CITATIONS" in line for line in out))


if __name__ == "__main__":
    unittest.main()
