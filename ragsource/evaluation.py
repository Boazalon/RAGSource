"""Evaluation runner (D-016): frozen protocol, fresh single-turn runs, budget caps, tracing hooks.

The runner receives only ``id``, ``category`` and ``question`` of each evaluation question. It never reads
reference material, so nothing but the question text and the retrieved passages can reach a prompt.
Tracing goes through a small ``Tracer`` interface; the Langfuse adapter implements it, tests use a recorder.
"""
import hashlib
import json
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ragsource.answer import INSTRUCTIONS, answer_question
from ragsource.llm import LLMError, urllib_transport

log = logging.getLogger("ragsource.evaluation")
QUESTION_FIELDS = {"id", "category", "question"}


class QuestionFileError(Exception):
    """A question file carries fields the runner must not see."""


class ProtocolMismatch(Exception):
    """The live pipeline differs from the frozen protocol."""


class BudgetExceeded(RuntimeError):
    """A request or cost cap would be exceeded; nothing was sent."""


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def text_sha256(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


# --- questions and protocol -------------------------------------------------------------------------

def load_questions(path):
    """Return the question dicts. Any field beyond id, category and question is refused, so a file that
    mixes in reference answers cannot be fed to the runner by mistake."""
    questions = json.loads(Path(path).read_text(encoding="utf8"))["questions"]
    for q in questions:
        extra = set(q) - QUESTION_FIELDS
        if extra or not QUESTION_FIELDS <= set(q):
            raise QuestionFileError(f"{q.get('id', '?')}: fields must be exactly {sorted(QUESTION_FIELDS)}, got {sorted(q)}")
    return questions


def load_protocol(path):
    protocol = json.loads(Path(path).read_text(encoding="utf8"))
    if protocol.get("status") != "frozen":
        raise ProtocolMismatch("protocol is not frozen")
    return protocol


def live_settings(*, model, collection_sha256, questions_path, graph_path, graph_retriever_defaults, evidence_limit,
                  temperature, max_tokens, max_http_retries, max_format_reasks, instructions=INSTRUCTIONS):
    """The values of the running pipeline, shaped like the protocol, for ``check_protocol``."""
    return {
        "collection_sha256": collection_sha256,
        "questions_sha256": file_sha256(questions_path),
        "model": model, "temperature": temperature, "max_tokens": max_tokens,
        "max_http_retries": max_http_retries, "max_format_reasks": max_format_reasks,
        "instructions_sha256": text_sha256(instructions),
        "evidence_limit": evidence_limit,
        "graph_sha256": file_sha256(graph_path),
        "graph": dict(graph_retriever_defaults),
    }


def check_protocol(protocol, live):
    """List every difference between the frozen protocol and the live pipeline (empty list = identical)."""
    a, g = protocol["answering"], protocol["graph"]
    expected = {
        "collection_sha256": protocol["collection_sha256"], "questions_sha256": protocol["questions"]["sha256"],
        "model": a["model"], "temperature": a["temperature"], "max_tokens": a["max_tokens"],
        "max_http_retries": a["max_http_retries"], "max_format_reasks": a["max_format_reasks"],
        "instructions_sha256": a["instructions_sha256"], "evidence_limit": protocol["evidence"]["limit_tokens"],
        "graph_sha256": g["graph_sha256"],
        "graph": {**{k: v for k, v in g.items() if k not in ("graph_sha256", "extraction_prompt_sha256")},
                  "k": protocol["evidence"]["candidates_per_question"]},
    }
    return [f"{key}: protocol {expected[key]!r} != live {live.get(key)!r}" for key in expected if live.get(key) != expected[key]]


# --- tracing interface --------------------------------------------------------------------------------

class _NullObservation:
    trace_id = None

    def update(self, **fields):
        pass

    def score(self, name, value, comment=None):
        pass


class NullTracer:
    """Does nothing; used when no trace backend is configured."""

    @contextmanager
    def observe(self, kind, name, input=None, metadata=None, model=None, tags=None):
        yield _NullObservation()

    def flush(self):
        pass


class RecordingTracer:
    """Keeps observations in memory (tests, and a local copy of what a backend would receive)."""

    def __init__(self):
        self.observations, self._stack = [], []

    @contextmanager
    def observe(self, kind, name, input=None, metadata=None, model=None, tags=None):
        entry = {"kind": kind, "name": name, "input": input, "metadata": dict(metadata or {}), "model": model,
                 "tags": list(tags or []), "parent": self._stack[-1] if self._stack else None,
                 "output": None, "scores": [], "started": time.perf_counter()}
        entry["index"] = len(self.observations)
        self.observations.append(entry)
        self._stack.append(entry["index"])
        recorder = self

        class Handle:
            trace_id = f"local-{entry['index']}"

            def update(self, **fields):
                for key, value in fields.items():
                    if key == "metadata":
                        entry["metadata"].update(value)
                    else:
                        entry[key] = value

            def score(self, name, value, comment=None):
                entry["scores"].append({"name": name, "value": value, "comment": comment})

        try:
            yield Handle()
        finally:
            entry["seconds"] = time.perf_counter() - entry["started"]
            recorder._stack.pop()

    def flush(self):
        pass


# --- budget and instrumentation ---------------------------------------------------------------------------

class RunBudget:
    """Counts every HTTP request and the estimated spend; refuses a request that would pass a cap."""

    def __init__(self, max_requests, max_usd, price_prompt, price_completion, worst_prompt_tokens, worst_completion_tokens):
        self.max_requests, self.max_usd = max_requests, max_usd
        self.price_prompt, self.price_completion = price_prompt, price_completion
        self.worst_case_usd = worst_prompt_tokens * price_prompt + worst_completion_tokens * price_completion
        self.requests = self.prompt_tokens = self.completion_tokens = 0

    @classmethod
    def from_protocol(cls, protocol, mode):
        b = protocol["budget"]
        caps = b[mode]
        return cls(caps["max_model_requests"], caps["max_usd"], b["price_usd_per_token"]["prompt"],
                   b["price_usd_per_token"]["completion"], b["worst_case_call"]["prompt_tokens"],
                   b["worst_case_call"]["completion_tokens"])

    @property
    def usd(self):
        return self.prompt_tokens * self.price_prompt + self.completion_tokens * self.price_completion

    def snapshot(self):
        return (self.requests, self.prompt_tokens, self.completion_tokens)

    def transport(self, inner=urllib_transport):
        """A transport for ``OpenRouterClient`` that counts requests and enforces both caps before sending."""

        def counted(url, headers, body, timeout):
            if self.requests >= self.max_requests:
                raise BudgetExceeded(f"request cap of {self.max_requests} reached")
            if self.usd + self.worst_case_usd > self.max_usd:
                raise BudgetExceeded(f"cost cap ${self.max_usd} would be exceeded (spent ${self.usd:.6f})")
            self.requests += 1
            return inner(url, headers, body, timeout)

        return counted


class InstrumentedLLM:
    """Wraps the model client: records usage in the budget and shows each call as a generation in the trace."""

    def __init__(self, llm, budget, tracer):
        self._llm, self._budget, self._tracer = llm, budget, tracer
        self.model = llm.model

    def complete(self, messages, **kwargs):
        with self._tracer.observe("generation", "openrouter.chat", input=messages, model=self._llm.model,
                                  metadata={"temperature": kwargs.get("temperature", 0)}) as obs:
            try:
                response = self._llm.complete(messages, **kwargs)
            except Exception as error:
                obs.update(level="ERROR", status_message=f"{type(error).__name__}: {error}")
                raise
            self._budget.prompt_tokens += response.prompt_tokens
            self._budget.completion_tokens += response.completion_tokens
            obs.update(output=response.text, model=response.model,
                       usage={"input": response.prompt_tokens, "output": response.completion_tokens},
                       cost={"input": response.prompt_tokens * self._budget.price_prompt,
                             "output": response.completion_tokens * self._budget.price_completion},
                       metadata={"elapsed_seconds": round(response.elapsed_seconds, 3), "http_attempts": response.attempts})
            return response


def traced_retrieve(retrieve, tracer):
    def wrapped(question):
        with tracer.observe("retriever", "retrieve", input={"question": question}) as obs:
            items = retrieve(question)
            obs.update(output={"candidate_ids": [item["id"] for item in items]})
            return items

    return wrapped


# --- one run -----------------------------------------------------------------------------------------------

@dataclass
class RunRecord:
    run_id: str
    protocol_id: str
    question_id: str
    category: str
    method: str
    question: str
    started_at: str
    outcome: str  # answered | format_failed | error | budget_stopped
    status: str = ""
    answer: str = ""
    verified: bool = False
    note: str = ""
    citations: list = field(default_factory=list)  # {passage_id, source_url, text}, text from the passage store
    unknown_ids: list = field(default_factory=list)
    evidence_ids: list = field(default_factory=list)
    evidence_tokens: "int | None" = None
    model: str = ""
    prompt_tokens: "int | None" = None  # provider-reported, summed over this run's calls; None = unavailable
    completion_tokens: "int | None" = None
    http_requests: int = 0
    elapsed_seconds: "float | None" = None
    estimated_cost_usd: "float | None" = None
    error: "dict | None" = None
    relations_shown: list = field(default_factory=list)
    linked_entities: list = field(default_factory=list)
    trace_id: "str | None" = None
    raw_output: str = field(default="", repr=False)


def evaluate_question(question, method, retrieve, llm, count_tokens, tokenizer_label, protocol, budget, tracer=None,
                      trace_source=None, run_id=None):
    """Run one question once with one method and return a ``RunRecord``. Never raises for a model failure.

    ``llm`` must already use ``budget.transport()``. ``trace_source`` (GraphRAG) returns the retriever's last trace.
    """
    tracer = tracer or NullTracer()
    run_id = run_id or uuid.uuid4().hex[:8]
    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    base = dict(run_id=run_id, protocol_id=protocol["protocol_id"], question_id=question["id"],
                category=question["category"], method=method, question=question["question"], started_at=started_at)
    before = budget.snapshot()
    started = time.perf_counter()
    metadata = {"question_id": question["id"], "category": question["category"], "method": method,
                "protocol_id": protocol["protocol_id"], "run_id": run_id,
                "collection_sha256": protocol["collection_sha256"], "model": protocol["answering"]["model"]}
    with tracer.observe("span", f"question {question['id']} / {method}", input={"question": question["question"]},
                        metadata=metadata, tags=[method, question["category"], protocol["protocol_id"]]) as root:
        instrumented = InstrumentedLLM(llm, budget, tracer)
        try:
            result = answer_question(question["question"], traced_retrieve(retrieve, tracer), instrumented, count_tokens,
                                     tokenizer_label, evidence_limit=protocol["evidence"]["limit_tokens"],
                                     max_format_retries=protocol["answering"]["max_format_reasks"])
            record = _from_result(base, result, trace_source)
        except BudgetExceeded as error:
            record = RunRecord(outcome="budget_stopped", error={"type": "BudgetExceeded", "message": str(error)}, **base)
        except LLMError as error:
            record = RunRecord(outcome="error", error={"type": type(error).__name__, "message": str(error)[:300],
                                                       "status": getattr(error, "status", None),
                                                       "attempts": getattr(error, "attempts", None),
                                                       "elapsed_seconds": getattr(error, "elapsed", None)}, **base)
        record.elapsed_seconds = time.perf_counter() - started
        requests, prompt, completion = (a - b for a, b in zip(budget.snapshot(), before))
        record.http_requests = requests
        # Usage is known when the model answered, or when an earlier call of this run returned some; a run whose
        # calls all failed has no provider usage, which is recorded as unavailable (None), never as zero.
        usage_known = record.outcome in ("answered", "format_failed") or prompt > 0
        if usage_known:
            record.prompt_tokens, record.completion_tokens = prompt, completion
            record.estimated_cost_usd = prompt * budget.price_prompt + completion * budget.price_completion
        record.trace_id = root.trace_id
        root.update(output={"outcome": record.outcome, "status": record.status, "answer": record.answer,
                            "verified": record.verified, "cited_ids": [c["passage_id"] for c in record.citations],
                            "evidence_ids": record.evidence_ids, "evidence_tokens": record.evidence_tokens},
                    metadata={"http_requests": record.http_requests, "elapsed_seconds": round(record.elapsed_seconds, 3),
                              "estimated_cost_usd": record.estimated_cost_usd})
        root.score("citations_verified_by_code", 1.0 if record.verified else 0.0, record.note or record.outcome)
    log.info("run %s %s/%s outcome=%s status=%s verified=%s requests=%d %.2fs cost=%s", run_id, question["id"], method,
             record.outcome, record.status, record.verified, record.http_requests, record.elapsed_seconds,
             record.estimated_cost_usd)
    return record


def _from_result(base, result, trace_source):
    graph = trace_source() if trace_source else {}
    return RunRecord(
        outcome="format_failed" if result.status == "failed" else "answered", status=result.status,
        answer=result.answer, verified=result.verified, note=result.note,
        citations=[{"passage_id": c.passage_id, "source_url": c.source_url, "text": c.text} for c in result.citations],
        unknown_ids=list(result.unknown_ids), evidence_ids=list(result.evidence_ids),
        evidence_tokens=result.evidence_tokens, model=result.model, raw_output=result.raw_output,
        relations_shown=[{"edge_id": r["edge_id"], "text": r["text"], "passage_id": r["passage_id"]} for r in result.used_relations],
        linked_entities=[s["name"] for s in graph.get("seeds", [])], **base)


# --- a whole run ----------------------------------------------------------------------------------------------

def run_evaluation(questions, engines, protocol, budget, tracer=None, sink=None, checkpoint=None, skip=(), run_id=None):
    """Run every question with every method (protocol order). ``engines[method]`` is a dict with ``retrieve``,
    ``llm``, ``count_tokens``, ``tokenizer_label`` and optional ``trace_source``. Each record goes to ``sink``
    as soon as it exists, so a crash keeps earlier results. Failed runs are kept, not retried. ``checkpoint(record)``
    is called once, after the first record (it may raise to stop the run); ``skip`` holds (question id, method) pairs
    that already have a record (resuming), which are never run again."""
    run_id = run_id or uuid.uuid4().hex[:8]
    records = []
    for question in questions:
        for method in protocol["methods"]:
            if (question["id"], method) in skip:
                continue
            engine = engines[method]
            record = evaluate_question(question, method, engine["retrieve"], engine["llm"], engine["count_tokens"],
                                       engine["tokenizer_label"], protocol, budget, tracer,
                                       engine.get("trace_source"), run_id=run_id)
            records.append(record)
            if sink:
                sink(record)
            if checkpoint and len(records) == 1:
                checkpoint(record)
    return records


def totals(records):
    """Totals over a set of records; unavailable values are skipped, and their number is reported."""
    known = [r for r in records if r.estimated_cost_usd is not None]
    return {"runs": len(records), "outcomes": {o: sum(r.outcome == o for r in records) for o in sorted({r.outcome for r in records})},
            "http_requests": sum(r.http_requests for r in records),
            "prompt_tokens": sum(r.prompt_tokens or 0 for r in records),
            "completion_tokens": sum(r.completion_tokens or 0 for r in records),
            "estimated_cost_usd": sum(r.estimated_cost_usd for r in known), "runs_without_cost": len(records) - len(known),
            "elapsed_seconds": sum(r.elapsed_seconds or 0 for r in records)}


def record_as_dict(record):
    return asdict(record)


def resume_state(saved, budget):
    """From records saved by an interrupted run: the pairs already done, and the budget charged with their usage."""
    for r in saved:
        budget.requests += r["http_requests"]
        budget.prompt_tokens += r["prompt_tokens"] or 0
        budget.completion_tokens += r["completion_tokens"] or 0
    return {(r["question_id"], r["method"]) for r in saved}
