"""Langfuse adapter and dataset items, offline: the real SDK exports to an in-memory exporter, no network."""
import json
import unittest
from pathlib import Path

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from ragsource.evaluation import load_protocol, load_questions
from scripts.upload_dataset import build_items, compare

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = load_protocol(ROOT / "eval" / "protocol.json")


_keys = iter(range(1000))


def _unique_key():
    """The SDK shares one client per public key, so every test needs its own key (and its own exporter)."""
    return f"pk-test-{next(_keys)}"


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
        client = Langfuse(public_key=_unique_key(), secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=exporter,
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



class LinkageTests(unittest.TestCase):
    def tracer(self):
        from langfuse import Langfuse

        from ragsource.langfuse_tracer import LangfuseTracer

        exporter = InMemorySpanExporter()
        client = Langfuse(public_key=_unique_key(), secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=exporter)
        tracer = LangfuseTracer(client)
        tracer.link_to_dataset("ds-1", "proj-1", ["EQ1", "EQ2"], {"rag": "run-rag", "graph": "run-graph"})
        return tracer, client, exporter

    def spans(self, client, exporter):
        client._resources.tracer_provider.force_flush()
        return {s.name: s for s in exporter.get_finished_spans()}

    def test_root_and_children_carry_the_dataset_item_run_attributes(self):
        import hashlib

        tracer, client, exporter = self.tracer()
        with tracer.observe("span", "q", metadata={"question_id": "EQ2", "method": "graph"}):
            with tracer.observe("retriever", "retrieve"):
                pass
        spans = self.spans(client, exporter)
        expected_id = hashlib.sha256(json.dumps(["langfuse-experiment-v1", "proj-1", "ds-1", "run-graph"],
                                                separators=(",", ":")).encode()).hexdigest()[:16]
        for name in ("q", "retrieve"):
            a = spans[name].attributes
            self.assertEqual((expected_id, "run-graph", "ds-1", "EQ2"),
                             (a["langfuse.experiment.id"], a["langfuse.experiment.name"],
                              a["langfuse.experiment.dataset.id"], a["langfuse.experiment.item.id"]), name)
            self.assertEqual("sdk-experiment", a["langfuse.environment"], name)
        self.assertEqual(format(spans["q"].context.span_id, "016x"),
                         spans["retrieve"].attributes["langfuse.experiment.item.root_observation_id"])

    def test_the_two_methods_of_one_question_belong_to_different_runs(self):
        tracer, client, exporter = self.tracer()
        for method in ("rag", "graph"):
            with tracer.observe("span", f"q {method}", metadata={"question_id": "EQ1", "method": method}):
                pass
        spans = self.spans(client, exporter)
        ids = {spans[f"q {m}"].attributes["langfuse.experiment.id"] for m in ("rag", "graph")}
        self.assertEqual(2, len(ids))

    def test_a_question_that_is_not_a_dataset_item_is_refused(self):
        tracer, _, _ = self.tracer()
        with self.assertRaises(ValueError):
            with tracer.observe("span", "q", metadata={"question_id": "DQ1", "method": "rag"}):
                pass

    def test_unlinked_roots_stay_plain_traces(self):
        from langfuse import Langfuse

        from ragsource.langfuse_tracer import LangfuseTracer

        exporter = InMemorySpanExporter()
        client = Langfuse(public_key=_unique_key(), secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=exporter)
        with LangfuseTracer(client).observe("span", "plain", metadata={"question_id": "EQ1", "method": "rag"}):
            pass
        client._resources.tracer_provider.force_flush()
        self.assertNotIn("langfuse.experiment.id", exporter.get_finished_spans()[0].attributes)

    def test_linkage_check_accepts_the_right_item_and_rejects_wrong_ones(self):
        from types import SimpleNamespace as NS

        from scripts.verify_trace import check_linkage

        record = {"trace_id": "t1", "question_id": "EQ1"}
        good = NS(trace_id="t1", experiment_item_id="EQ1", experiment_dataset_id="ds-1", experiment_name="run-rag", expected_output={"a": 1})
        self.assertTrue(all(ok for _, ok, _ in check_linkage([good], record, "ds-1", "run-rag")))
        for field, value in (("experiment_item_id", "EQ2"), ("experiment_dataset_id", "other"), ("experiment_name", "run-graph")):
            bad = NS(**{**good.__dict__, field: value})
            self.assertFalse(all(ok for _, ok, _ in check_linkage([bad], record, "ds-1", "run-rag")), field)
        self.assertFalse(check_linkage([], record, "ds-1", "run-rag")[0][1])
        self.assertFalse(check_linkage([good, good], record, "ds-1", "run-rag")[0][1])



class ComparisonTableTests(unittest.TestCase):
    def record(self, **over):
        base = {"run_id": "r1", "protocol_id": "p", "question_id": "EQ1", "category": "direct", "method": "rag", "question": "q?",
                "outcome": "answered", "status": "answered", "answer": "a", "verified": True, "note": "", "citations": [
                    {"passage_id": "D01-P1", "source_url": "u", "text": "stored text"}], "unknown_ids": [], "evidence_ids": [],
                "evidence_tokens": 1900, "prompt_tokens": 2100, "completion_tokens": 50, "http_requests": 1, "elapsed_seconds": 1.5,
                "estimated_cost_usd": 0.0005, "error": None, "relations_shown": []}
        return {**base, **over}

    def test_judgment_columns_are_left_empty_and_unavailable_values_are_named(self):
        from scripts.make_comparison import markdown, rows_for

        failed = self.record(question_id="EQ2", outcome="error", status="", verified=False, citations=[], prompt_tokens=None,
                             completion_tokens=None, estimated_cost_usd=None, evidence_tokens=None, error={"status": 429})
        records = [self.record(), failed]
        rows = rows_for(records, {})
        self.assertEqual([("", ""), ("", "")], [(r["answer_correctness"], r["citation_support"]) for r in rows])
        self.assertEqual(("unavailable", "unavailable"), (rows[1]["cost_usd"], rows[1]["prompt_tokens"]))
        answers = {q: {"expected_answer": "ref", "supporting": []} for q in ("EQ1", "EQ2")}
        text = markdown(records, rows, answers, {})
        self.assertIn("1 failed or stopped", text)
        self.assertIn("1 runs without usage", text)
        self.assertIn("\"stored text\"", text)  # cited text comes from the saved passage


    def test_recorded_judgments_fill_the_columns_and_the_summary_counts_them(self):
        from scripts.make_comparison import markdown, rows_for, summary

        judgments = [{"question": "EQ1", "method": "rag", "answer_correctness": "correct", "citation_support": "supported", "note": ""},
                     {"question": "EQ1", "method": "graph", "answer_correctness": "partly_correct", "citation_support": "not_applicable", "note": "n"}]
        records = [self.record(), self.record(method="graph")]
        rows = rows_for(records, {}, judgments)
        self.assertEqual(["correct", "partly_correct"], [r["answer_correctness"] for r in rows])
        self.assertIn("| GraphRAG | 0 | 1 | 0 | 0 | 0 | 0 | 1 |", "\n".join(summary(rows)))
        self.assertIn("note: n", markdown(records, rows, {"EQ1": {"expected_answer": "ref", "supporting": []}}, {}))

    def test_the_judgment_file_uses_only_allowed_values_and_covers_all_sixteen_runs(self):
        data = json.loads((ROOT / "eval" / "runs" / "judgments_83c9fe20.json").read_text())
        self.assertEqual(16, len({(j["question"], j["method"]) for j in data["judgments"]}))
        for j in data["judgments"]:
            self.assertIn(j["answer_correctness"], data["scales"]["answer_correctness"])
            self.assertIn(j["citation_support"], data["scales"]["citation_support"])


if __name__ == "__main__":
    unittest.main()
