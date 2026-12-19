"""CLI session tests: scripted input, fake engine, no model and no network."""
import unittest
from dataclasses import replace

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

    def test_unavailable_graph_is_refused_with_its_reason_and_asks_again(self):
        session, out = make(["graph", "rag", "exit"], lambda q, p: result())
        session.unavailable = {"graph": "saved graph has collection_sha256='x'"}
        session.run()
        self.assertTrue(any("GraphRAG is unavailable: saved graph has" in line for line in out))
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


class GraphSessionTests(unittest.TestCase):
    RELATION = {"edge_id": "E1", "text": "cyclin D -[phosphorylates]-> RB", "passage_id": "D05-P14", "quote": "cyclin D-CDK4/6 phosphorylates Rb"}

    def session(self, inputs):
        graph_result = replace(result(), used_relations=[self.RELATION],
                               graph_trace={"seeds": [{"name": "RB", "how": "name"}], "promoted": ["D05-P14"]})
        feed, out = iter(inputs), []

        def read(prompt):
            try:
                return next(feed)
            except StopIteration:
                raise EOFError

        info = {"model": "m", "inspect": lambda name: [f"entity view of {name}"], "passage": lambda pid: [f"passage view of {pid}"]}
        engines = {"rag": (lambda q, p: result(), {"model": "m"}), "graph": (lambda q, p: graph_result, info)}
        return Session(engines, read, out.append), out

    def test_graph_answer_lists_linked_entities_and_relationships_used(self):
        session, out = self.session(["graph", "q?", "exit"])
        session.run()
        text = "\n".join(out)
        self.assertIn("Method: GraphRAG", text)
        self.assertIn("linked entities: RB (name)", text)
        self.assertIn("E1  cyclin D -[phosphorylates]-> RB  [D05-P14]", text)
        self.assertIn("not these hints, are the evidence", text)

    def test_inspection_commands_use_the_engine_info_and_do_not_ask_the_model(self):
        session, out = self.session(["graph", "/graph RB", "/passage d05-p14", "/graph", "exit"])
        session.run()
        text = "\n".join(out)
        self.assertIn("entity view of RB", text)
        self.assertIn("passage view of d05-p14", text)
        self.assertIn("Usage: /graph <entity name>", text)
        self.assertNotIn("VERIFIED CITATIONS", text)

    def test_ordinary_rag_output_has_no_graph_section(self):
        session, out = self.session(["rag", "q?", "exit"])
        session.run()
        self.assertNotIn("Graph relationships", "\n".join(out))

    def test_commands_that_the_method_does_not_offer_are_reported(self):
        session, out = self.session(["rag", "/graph RB", "exit"])
        session.run()
        self.assertIn("Unknown or unavailable command", "\n".join(out))




class EnvFileTests(unittest.TestCase):
    def test_quoted_and_unquoted_values_are_loaded_without_the_quotes(self):
        import os
        import tempfile
        from pathlib import Path

        from ragsource.cli import load_env_file
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text('T_QUOTED="https://example.org"\nT_PLAIN=abc\nT_EMPTY=\n# T_COMMENT=x\n')
            for name in ("T_QUOTED", "T_PLAIN", "T_EMPTY"):
                os.environ.pop(name, None)
            load_env_file(path)
            self.assertEqual(("https://example.org", "abc", None),
                             (os.environ.get("T_QUOTED"), os.environ.get("T_PLAIN"), os.environ.get("T_EMPTY")))


if __name__ == "__main__":
    unittest.main()
