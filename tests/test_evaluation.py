"""Evaluation runner: frozen protocol, isolation, budget caps, failed runs and traces (offline, fake transport)."""
import json
import tempfile
import unittest
from pathlib import Path

from ragsource.answer import INSTRUCTIONS
from ragsource.evaluation import (BudgetExceeded, NullTracer, QuestionFileError, RecordingTracer, RunBudget,
                                  check_protocol, evaluate_question, file_sha256, load_protocol, load_questions,
                                  resume_state, run_evaluation, text_sha256, totals)
from ragsource.llm import OpenRouterClient

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = load_protocol(ROOT / "eval" / "protocol.json")
PASSAGES = [{"id": "D01-P1", "text": "p21 binds and inhibits Cdk/cyclin complexes.", "source_url": "https://example.org/d01"},
            {"id": "D02-P1", "text": "Checkpoints act at G1/S, G2/M and metaphase.", "source_url": "https://example.org/d02"}]
GOOD = json.dumps({"status": "answered", "answer": "p21 inhibits Cdk.", "cited_ids": ["D01-P1"]})
QUESTION = {"id": "EQX", "category": "direct", "question": "What does p21 do?"}


def http(content, prompt=100, completion=20, status=200):
    body = json.dumps({"model": "m", "choices": [{"message": {"content": content}}],
                       "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}).encode()
    return status, body, {}


class Rig:
    """A real ``OpenRouterClient`` over a scripted transport behind a real ``RunBudget``."""

    def __init__(self, replies, max_requests=10, max_usd=1.0, max_retries=2):
        self.sent, self.replies = [], list(replies)
        self.budget = RunBudget(max_requests, max_usd, 2e-7, 4e-7, 3200, 500)
        self.llm = OpenRouterClient(api_key="k", model="m", max_retries=max_retries, sleep=lambda s: None,
                                    transport=self.budget.transport(self._send))

    def _send(self, url, headers, body, timeout):
        self.sent.append(json.loads(body))
        return self.replies.pop(0)

    def run(self, question=QUESTION, method="rag", tracer=None):
        return evaluate_question(question, method, lambda q: PASSAGES, self.llm, lambda t: len(t.split()), "words",
                                 PROTOCOL, self.budget, tracer)


class QuestionFileTests(unittest.TestCase):
    def test_real_question_file_gives_only_id_category_and_question(self):
        questions = load_questions(ROOT / "eval" / "eval_questions.json")
        self.assertEqual(8, len(questions))
        self.assertTrue(all(set(q) == {"id", "category", "question"} for q in questions))

    def test_a_file_that_carries_reference_answers_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "q.json"
            path.write_text(json.dumps({"questions": [{**QUESTION, "expected_answer": "secret"}]}))
            with self.assertRaises(QuestionFileError):
                load_questions(path)


class FrozenProtocolTests(unittest.TestCase):
    """The protocol file must describe the files and code that exist now (drift detector)."""

    def test_protocol_matches_question_file_instructions_and_ids(self):
        questions = load_questions(ROOT / "eval" / "eval_questions.json")
        self.assertEqual(file_sha256(ROOT / "eval" / "eval_questions.json"), PROTOCOL["questions"]["sha256"])
        self.assertEqual([q["id"] for q in questions], PROTOCOL["questions"]["ids"])
        self.assertEqual(text_sha256(INSTRUCTIONS), PROTOCOL["answering"]["instructions_sha256"])
        data = json.loads((ROOT / "eval" / "eval_questions.json").read_text())
        self.assertEqual(data["collection_sha256"], PROTOCOL["collection_sha256"])

    def test_every_difference_between_protocol_and_live_pipeline_is_reported(self):
        a, g = PROTOCOL["answering"], PROTOCOL["graph"]
        live = {"collection_sha256": PROTOCOL["collection_sha256"], "questions_sha256": PROTOCOL["questions"]["sha256"],
                "model": a["model"], "temperature": a["temperature"], "max_tokens": a["max_tokens"],
                "max_http_retries": a["max_http_retries"], "max_format_reasks": a["max_format_reasks"],
                "instructions_sha256": a["instructions_sha256"], "evidence_limit": PROTOCOL["evidence"]["limit_tokens"],
                "graph_sha256": g["graph_sha256"],
                "graph": {**{k: v for k, v in g.items() if k not in ("graph_sha256", "extraction_prompt_sha256")},
                          "k": PROTOCOL["evidence"]["candidates_per_question"]}}
        self.assertEqual([], check_protocol(PROTOCOL, live))
        drifted = {**live, "model": "other/model", "graph": {**live["graph"], "relation_weight": 0.9}}
        problems = check_protocol(PROTOCOL, drifted)
        self.assertEqual(2, len(problems))
        self.assertTrue(any("model" in p for p in problems) and any("graph" in p for p in problems))


class RunTests(unittest.TestCase):
    def test_a_good_answer_is_recorded_with_usage_cost_and_stored_citation_text(self):
        rig = Rig([http(GOOD, 1000, 50)])
        record = rig.run()
        self.assertEqual("answered", record.outcome)
        self.assertTrue(record.verified)
        self.assertEqual(PASSAGES[0]["text"], record.citations[0]["text"])  # text from the store, not from the model
        self.assertEqual(["D01-P1", "D02-P1"], record.evidence_ids)
        self.assertEqual((1, 1000, 50), (record.http_requests, record.prompt_tokens, record.completion_tokens))
        self.assertAlmostEqual(1000 * 2e-7 + 50 * 4e-7, record.estimated_cost_usd)
        self.assertGreater(record.elapsed_seconds, 0)

    def test_each_run_is_a_fresh_two_message_request_and_nothing_is_cached(self):
        rig = Rig([http(GOOD), http(GOOD)])
        rig.run()
        rig.run()
        self.assertEqual(2, len(rig.sent))  # the same question twice means two model calls
        for payload in rig.sent:
            self.assertEqual(["system", "user"], [m["role"] for m in payload["messages"]])
        self.assertEqual(rig.sent[0]["messages"], rig.sent[1]["messages"])

    def test_invalid_json_twice_is_a_recorded_format_failure_with_both_calls_counted(self):
        rig = Rig([http("not json", 100, 5), http("still not", 110, 6)])
        record = rig.run()
        self.assertEqual(("format_failed", "failed", False), (record.outcome, record.status, record.verified))
        self.assertEqual((2, 210, 11), (record.http_requests, record.prompt_tokens, record.completion_tokens))

    def test_a_failing_provider_is_recorded_not_raised_and_every_retry_is_counted(self):
        rig = Rig([(429, b"rate limited", {})] * 3)
        record = rig.run()
        self.assertEqual("error", record.outcome)
        self.assertEqual((429, 3, 3), (record.error["status"], record.error["attempts"], record.http_requests))
        self.assertIsNone(record.estimated_cost_usd)  # no provider usage: unavailable, not zero
        self.assertIsNone(record.prompt_tokens)

    def test_request_cap_stops_before_sending_and_keeps_the_usage_already_seen(self):
        rig = Rig([http("not json", 100, 5)], max_requests=1)
        record = rig.run()
        self.assertEqual(("budget_stopped", 1), (record.outcome, record.http_requests))
        self.assertEqual(100, record.prompt_tokens)
        self.assertEqual(1, len(rig.sent))

    def test_cost_cap_refuses_a_call_whose_worst_case_would_pass_it(self):
        rig = Rig([http(GOOD)], max_usd=0.0001)  # worst case of one call is about $0.00084
        record = rig.run()
        self.assertEqual(("budget_stopped", 0, None), (record.outcome, record.http_requests, record.prompt_tokens))
        self.assertEqual([], rig.sent)

    def test_budget_exception_is_a_distinct_type(self):
        self.assertTrue(issubclass(BudgetExceeded, RuntimeError))


class TraceTests(unittest.TestCase):
    def test_trace_has_root_retrieval_and_generation_with_the_prompt_the_model_saw(self):
        rig, tracer = Rig([http(GOOD, 1000, 50)]), RecordingTracer()
        record = rig.run(tracer=tracer)
        kinds = [(o["kind"], o["parent"]) for o in tracer.observations]
        self.assertEqual([("span", None), ("retriever", 0), ("generation", 0)], kinds)
        root, retriever, generation = tracer.observations
        self.assertEqual(["rag", "direct", PROTOCOL["protocol_id"]], root["tags"])
        self.assertEqual(["D01-P1", "D02-P1"], retriever["output"]["candidate_ids"])
        self.assertIn("[D01-P1] p21 binds", generation["input"][1]["content"])  # passages sent are visible
        self.assertEqual({"input": 1000, "output": 50}, generation["usage"])
        self.assertAlmostEqual(1000 * 2e-7, generation["cost"]["input"])
        self.assertEqual("citations_verified_by_code", root["scores"][0]["name"])
        self.assertEqual(record.evidence_ids, root["output"]["evidence_ids"])

    def test_a_failed_model_call_marks_the_generation_as_error(self):
        rig, tracer = Rig([(500, b"boom", {})] * 3), RecordingTracer()
        rig.run(tracer=tracer)
        generation = next(o for o in tracer.observations if o["kind"] == "generation")
        self.assertEqual("ERROR", generation["level"])

    def test_the_null_tracer_is_accepted(self):
        self.assertEqual("answered", Rig([http(GOOD)]).run(tracer=NullTracer()).outcome)


class WholeRunTests(unittest.TestCase):
    def engines(self, rag, graph):
        make = lambda rig: {"retrieve": lambda q: PASSAGES, "llm": rig.llm, "count_tokens": lambda t: len(t.split()),
                            "tokenizer_label": "words"}
        return {"rag": make(rag), "graph": make(graph)}

    def test_order_is_question_by_question_rag_then_graph_and_a_failure_does_not_stop_the_run(self):
        shared = Rig([http(GOOD), (429, b"x", {}), (429, b"x", {}), (429, b"x", {}), http(GOOD), http(GOOD)])
        seen = []
        questions = [QUESTION, {**QUESTION, "id": "EQY"}]
        records = run_evaluation(questions, self.engines(shared, shared), PROTOCOL, shared.budget, sink=seen.append)
        self.assertEqual([("EQX", "rag"), ("EQX", "graph"), ("EQY", "rag"), ("EQY", "graph")],
                         [(r.question_id, r.method) for r in records])
        self.assertEqual(["answered", "error", "answered", "answered"], [r.outcome for r in records])
        self.assertEqual(records, seen)  # each record reached the sink

    def test_totals_keep_unavailable_costs_out_of_the_sum_and_report_them(self):
        shared = Rig([http(GOOD, 1000, 50), (429, b"x", {}), (429, b"x", {}), (429, b"x", {})])
        records = run_evaluation([QUESTION], self.engines(shared, shared), PROTOCOL, shared.budget)
        summary = totals(records)
        self.assertEqual((2, 1, 4), (summary["runs"], summary["runs_without_cost"], summary["http_requests"]))
        self.assertAlmostEqual(1000 * 2e-7 + 50 * 4e-7, summary["estimated_cost_usd"])


class CheckpointAndResumeTests(unittest.TestCase):
    engines = staticmethod(lambda rag, graph: WholeRunTests().engines(rag, graph))

    def test_checkpoint_runs_once_after_the_first_record_and_can_stop_the_run(self):
        rig, saved, seen = Rig([http(GOOD)] * 4), [], []

        def checkpoint(record):
            seen.append(record.method)
            raise SystemExit("stop")

        with self.assertRaises(SystemExit):
            run_evaluation([QUESTION], self.engines(rig, rig), PROTOCOL, rig.budget, sink=saved.append, checkpoint=checkpoint)
        self.assertEqual((["rag"], 1, 1), (seen, len(saved), len(rig.sent)))  # the first record is kept, nothing else ran

    def test_resume_skips_finished_pairs_and_charges_their_usage_to_the_caps(self):
        first = Rig([http(GOOD, 1000, 50), http(GOOD)])
        done = run_evaluation([QUESTION], self.engines(first, first), PROTOCOL, first.budget)[:1]
        rig = Rig([http(GOOD)])
        skip = resume_state([r.__dict__ for r in done], rig.budget)
        self.assertEqual({("EQX", "rag")}, skip)
        self.assertEqual((1, 1000, 50), (rig.budget.requests, rig.budget.prompt_tokens, rig.budget.completion_tokens))
        records = run_evaluation([QUESTION], self.engines(rig, rig), PROTOCOL, rig.budget, skip=skip)
        self.assertEqual([("EQX", "graph")], [(r.question_id, r.method) for r in records])
        self.assertEqual(1, len(rig.sent))


class MeasuredModeGuardTests(unittest.TestCase):
    def test_measured_mode_needs_approval_and_a_langfuse_tracer(self):
        from scripts.run_eval import main

        with self.assertRaises(SystemExit) as no_approval:
            main(["--measured"])
        self.assertIn("approval", str(no_approval.exception))
        with self.assertRaises(SystemExit) as no_tracer:
            main(["--measured", "--approved-by-student", "--tracer", "local"])
        self.assertIn("--tracer langfuse", str(no_tracer.exception))


class PromptIsolationTests(unittest.TestCase):
    def test_no_reference_answer_or_category_reaches_a_prompt_for_any_of_the_eight_questions(self):
        questions = load_questions(ROOT / "eval" / "eval_questions.json")
        answers = json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text())["answers"]
        rig = Rig([http(GOOD)] * 8)
        for q in questions:
            rig.run(q)
        self.assertEqual(8, len(rig.sent))
        for payload, q in zip(rig.sent, questions):
            prompt = " ".join(m["content"] for m in payload["messages"])
            self.assertIn(q["question"], prompt)
            self.assertNotIn(q["category"], prompt)
            for answer in answers:
                self.assertNotIn(answer["expected_answer"], prompt, answer["id"])


if __name__ == "__main__":
    unittest.main()
