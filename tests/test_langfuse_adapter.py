"""Langfuse adapter and dataset items, offline: the real SDK exports to an in-memory exporter, no network."""
import json
import unittest
from pathlib import Path

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ragsource.evaluation import load_protocol, load_questions
from scripts.upload_dataset import build_items, compare

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = load_protocol(ROOT / "eval" / "protocol.json")


class Remote:
    def __init__(self, item):
        self.id, self.input, self.expected_output, self.metadata = item["id"], item["input"], item["expected_output"], item["metadata"]


class DatasetItemTests(unittest.TestCase):
    def setUp(self):
        self.questions = load_questions(ROOT / "eval" / "eval_questions.json")
        self.answers = json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text())["answers"]
        self.items = build_items(self.questions, self.answers, PROTOCOL)

    def test_eight_items_with_the_question_alone_as_input(self):
        self.assertEqual(["EQ%d" % i for i in range(1, 9)], [i["id"] for i in self.items])
        for item, q in zip(self.items, self.questions):
            self.assertEqual({"question": q["question"]}, item["input"])
            self.assertEqual(q["category"], item["metadata"]["category"])
        self.assertEqual([], self.items[6]["expected_output"]["supporting_passage_ids"])  # absent question

    def test_reference_answers_are_in_expected_output_only(self):
        for item, a in zip(self.items, self.answers):
            self.assertEqual(a["expected_answer"], item["expected_output"]["expected_answer"])
            self.assertNotIn(a["expected_answer"], json.dumps(item["input"]) + json.dumps(item["metadata"]))

    def test_mismatched_ids_are_refused(self):
        with self.assertRaises(ValueError):
            build_items(self.questions[:7], self.answers, PROTOCOL)

    def test_compare_reports_missing_and_changed_items(self):
        remote = [Remote(i) for i in self.items]
        self.assertEqual([], compare(self.items, remote))
        remote[0].input = {"question": "changed"}
        self.assertEqual(["EQ1.input differs"], compare(self.items, remote))
        self.assertEqual(["missing remotely: EQ8"], compare(self.items, [Remote(i) for i in self.items[:7]]))


class TracerTests(unittest.TestCase):
    def test_observations_nest_and_carry_model_usage_cost_and_the_prompt(self):
        from langfuse import Langfuse

        from ragsource.langfuse_tracer import LangfuseTracer

        exporter = InMemorySpanExporter()
        client = Langfuse(public_key="pk-test", secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=exporter,
                          tracing_enabled=True)
        tracer = LangfuseTracer(client)
        with tracer.observe("span", "question EQX / rag", input={"question": "q"}, metadata={"method": "rag"},
                            tags=["rag", "direct"]) as root:
            with tracer.observe("retriever", "retrieve", input={"question": "q"}) as r:
                r.update(output={"candidate_ids": ["D01-P1"]})
            with tracer.observe("generation", "openrouter.chat", input=[{"role": "user", "content": "[D01-P1] text"}],
                                model="google/gemma-4-31b-it") as g:
                g.update(output="{}", usage={"input": 100, "output": 5}, cost={"input": 2e-5, "output": 2e-6})
            root.update(output={"verified": True})
        client._resources.tracer_provider.force_flush()
        spans = {s.name: s for s in exporter.get_finished_spans()}
        self.assertEqual({"question EQX / rag", "retrieve", "openrouter.chat"}, set(spans))
        root_span = spans["question EQX / rag"]
        self.assertEqual(root_span.context.span_id, spans["retrieve"].parent.span_id)
        self.assertEqual(root_span.context.span_id, spans["openrouter.chat"].parent.span_id)
        generation = spans["openrouter.chat"].attributes
        self.assertEqual("generation", generation["langfuse.observation.type"])
        self.assertEqual("google/gemma-4-31b-it", generation["langfuse.observation.model.name"])
        self.assertIn('"input": 100', generation["langfuse.observation.usage_details"])
        self.assertIn("[D01-P1] text", generation["langfuse.observation.input"])
        self.assertEqual("retriever", spans["retrieve"].attributes["langfuse.observation.type"])
        self.assertIn("rag", root_span.attributes["langfuse.trace.tags"])


if __name__ == "__main__":
    unittest.main()
