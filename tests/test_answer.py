"""Answering pipeline tests: fake retriever and fake LLM, fixed passages, no network."""
import json
import unittest

from ragsource.answer import AnswerFormatError, answer_question, parse_answer
from ragsource.llm import LLMResponse

PASSAGES = [
    {"id": "D04-P1", "text": "p21 binds CDK and halts the cycle.", "source_url": "http://x/4"},
    {"id": "D05-P2", "text": "ATM activates p53 after damage.", "source_url": "http://x/5"},
]
OFF_EVIDENCE = {"id": "D08-P1", "text": "never sent to the model", "source_url": "http://x/8"}


def words(text):
    return len(text.split())


def reply(status="answered", answer="p21 inhibits CDK.", ids=("D04-P1",)):
    return json.dumps({"status": status, "answer": answer, "cited_ids": list(ids)})


class FakeLLM:
    def __init__(self, *texts):
        self.texts, self.messages = list(texts), []

    def complete(self, messages, **kw):
        self.messages.append(messages)
        return LLMResponse(self.texts.pop(0), "fake-model", 100, 20, 0.01, 1)


def run(llm, evidence_limit=2000, passages=PASSAGES, **kw):
    return answer_question("What does p21 do?", lambda q: passages, llm, words, "words", evidence_limit, **kw)


class ParseAnswerTests(unittest.TestCase):
    def test_valid_and_fenced_output(self):
        self.assertEqual(parse_answer(reply()).cited_ids, ["D04-P1"])
        self.assertEqual(parse_answer("```json\n" + reply() + "\n```").status, "answered")

    def test_rejects_bad_outputs(self):
        bad = ["not json", "[1]", reply(status="maybe"), reply(answer="  "),
               json.dumps({"status": "answered", "answer": "a", "cited_ids": "D04-P1"}),
               json.dumps({"status": "answered", "answer": "a", "cited_ids": [1]}),
               json.dumps({"status": "answered", "answer": "a"})]
        for text in bad:
            with self.assertRaises(AnswerFormatError, msg=text):
                parse_answer(text)


class AnswerPipelineTests(unittest.TestCase):
    def test_valid_citation_is_verified_and_text_comes_from_the_store(self):
        r = run(FakeLLM(reply(ids=("D04-P1", "D04-P1"))))
        self.assertTrue(r.verified)
        self.assertEqual([c.passage_id for c in r.citations], ["D04-P1"])
        self.assertEqual(r.citations[0].text, PASSAGES[0]["text"])
        self.assertEqual(r.citations[0].source_url, "http://x/4")

    def test_invented_id_is_rejected_and_answer_is_not_verified(self):
        r = run(FakeLLM(reply(ids=("D04-P1", "D99-P9"))))
        self.assertFalse(r.verified)
        self.assertEqual(r.unknown_ids, ["D99-P9"])
        self.assertEqual([c.passage_id for c in r.citations], ["D04-P1"])
        self.assertIn("UNVERIFIED", r.note)

    def test_existing_passage_that_was_not_sent_counts_as_unknown(self):
        r = run(FakeLLM(reply(ids=("D08-P1",))), passages=PASSAGES + [OFF_EVIDENCE], evidence_limit=16)
        self.assertEqual(r.unknown_ids, ["D08-P1"])
        self.assertFalse(r.verified)

    def test_evidence_claim_without_citations_is_unverified(self):
        r = run(FakeLLM(reply(ids=())))
        self.assertFalse(r.verified)

    def test_not_in_documents_without_citations_needs_none(self):
        r = run(FakeLLM(reply(status="not_in_documents", answer="Not stated.", ids=())))
        self.assertTrue(r.verified)
        self.assertIn("no citations required", r.note)

    def test_invalid_json_gets_one_bounded_reask_then_succeeds(self):
        llm = FakeLLM("sorry, here you go", reply())
        r = run(llm)
        self.assertEqual((len(llm.messages), r.model_calls, r.verified), (2, 2, True))
        self.assertEqual(r.prompt_tokens, 200)

    def test_invalid_json_twice_is_failed_and_unverified(self):
        llm = FakeLLM("nope", "still nope")
        r = run(llm)
        self.assertEqual((r.status, r.verified, len(llm.messages)), ("failed", False, 2))
        self.assertEqual(r.raw_output, "still nope")

    def test_evidence_respects_limit_and_excludes_question_and_instructions(self):
        llm = FakeLLM(reply())
        r = run(llm, evidence_limit=8)  # one passage: "[D04-P1]" + 7 words = 8
        self.assertEqual((r.evidence_tokens, r.evidence_limit), (8, 8))
        user = llm.messages[0][1]["content"]
        self.assertIn("[D04-P1]", user)
        self.assertNotIn("[D05-P2]", user)
        self.assertIn("What does p21 do?", user)  # the question is sent but not counted


if __name__ == "__main__":
    unittest.main()
