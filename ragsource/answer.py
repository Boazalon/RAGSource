"""Answering pipeline: retrieve -> evidence -> model -> validate JSON -> resolve citations (D-012)."""
import json
import logging
import re
import time
from dataclasses import dataclass, field

from ragsource.citations import resolve_citations
from ragsource.evidence import EVIDENCE_LIMIT, build_evidence

log = logging.getLogger("ragsource.answer")
STATUSES = ("answered", "partial", "not_in_documents", "conflicting")

INSTRUCTIONS = (
    "You answer questions using ONLY the evidence passages provided. Each passage starts with its ID in "
    "square brackets. Do not use outside knowledge. Reply with one JSON object and nothing else:\n"
    '{"status": "answered" | "partial" | "not_in_documents" | "conflicting", '
    '"answer": "<short answer>", "cited_ids": ["<passage ID>", ...]}\n'
    "Use \"not_in_documents\" when the evidence does not contain the answer, \"partial\" when it contains "
    "only part of it, and \"conflicting\" when passages disagree (say how in the answer). "
    "Cite only IDs that appear in the evidence."
)


class AnswerFormatError(Exception):
    """The model output is not the required JSON object."""


@dataclass(frozen=True)
class ParsedAnswer:
    status: str
    answer: str
    cited_ids: list


def parse_answer(text):
    """Strictly validate the model output. Only a surrounding code fence is tolerated."""
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(body)
    except ValueError as error:
        raise AnswerFormatError(f"not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise AnswerFormatError("JSON value is not an object")
    if data.get("status") not in STATUSES:
        raise AnswerFormatError(f"status must be one of {STATUSES}")
    if not isinstance(data.get("answer"), str) or not data["answer"].strip():
        raise AnswerFormatError("answer must be a non-empty string")
    ids = data.get("cited_ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise AnswerFormatError("cited_ids must be a list of strings")
    return ParsedAnswer(data["status"], data["answer"].strip(), ids)


@dataclass(frozen=True)
class AnswerResult:
    question: str
    status: str  # model status, or "failed" when no valid JSON was obtained
    answer: str
    citations: list  # verified Citation objects (text and URL from the passage store)
    unknown_ids: list  # IDs the model cited that were not in the evidence sent
    verified: bool
    note: str  # why the answer is or is not verified
    evidence_tokens: int
    evidence_limit: int
    tokenizer: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_calls: int = 0
    elapsed_seconds: float = 0.0
    used_relations: list = field(default_factory=list)  # graph relations shown to the model (GraphRAG only)
    graph_trace: dict = field(default_factory=dict)  # how the graph influenced retrieval (GraphRAG only)
    raw_output: str = field(default="", repr=False)
    evidence_ids: list = field(default_factory=list)  # IDs of the passages actually sent, in the order sent
    evidence_text: str = field(default="", repr=False)  # the exact evidence block sent (what a trace must show)


def build_messages(question, evidence_text):
    return [{"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": f"Evidence:\n\n{evidence_text}\n\nQuestion: {question}"}]


def _verdict(parsed, result):
    """Verified only if every cited ID was in the evidence and the status is backed by citations."""
    if result.unknown_ids:
        return False, f"UNVERIFIED: model cited IDs that were not in the evidence: {result.unknown_ids}"
    if parsed.status == "not_in_documents":
        return True, "no citations required (answer says the evidence is missing)"
    if not result.citations:
        return False, "UNVERIFIED: no citations for an answer that claims evidence"
    return True, "all cited IDs resolved against the evidence that was sent"


def answer_question(question, retrieve, llm, count_tokens, tokenizer_label, evidence_limit=EVIDENCE_LIMIT,
                    max_format_retries=1, progress=None):
    """Run the whole pipeline once. The model's text is never used as citation text."""
    started = time.perf_counter()
    say = progress or (lambda message: None)
    say("retrieving passages")
    log.info("question received (%d characters): %s", len(question), question[:200])
    retrieval_started = time.perf_counter()
    ranked = retrieve(question)
    log.info("retrieval done: %d candidates in %.3fs", len(ranked), time.perf_counter() - retrieval_started)
    evidence = build_evidence(ranked, count_tokens, evidence_limit)
    say(f"evidence: {len(evidence.items)} passages, {evidence.tokens}/{evidence.limit} tokens")
    log.info("evidence: %d passages, %d/%d tokens (%s), skipped=%d", len(evidence.items), evidence.tokens,
             evidence.limit, tokenizer_label, len(evidence.skipped_ids))
    messages = build_messages(question, evidence.text)
    used_relations = list({r['edge_id']: r for item in evidence.items for r in item.get('relations', [])}.values())
    calls = prompt_tokens = completion_tokens = 0
    parsed, error, response = None, "", None
    for _ in range(max_format_retries + 1):
        say("asking the model")
        response = llm.complete(messages)
        calls += response.attempts
        prompt_tokens += response.prompt_tokens
        completion_tokens += response.completion_tokens
        try:
            parsed = parse_answer(response.text)
            break
        except AnswerFormatError as problem:
            error = str(problem)
            log.warning("model output rejected: %s", error)
            messages = messages + [{"role": "assistant", "content": response.text},
                                   {"role": "user", "content": f"Invalid format ({error}). Reply with the JSON object only."}]
    common = dict(question=question, evidence_tokens=evidence.tokens, evidence_limit=evidence.limit,
                  tokenizer=tokenizer_label, model=response.model, prompt_tokens=prompt_tokens,
                  completion_tokens=completion_tokens, model_calls=calls,
                  elapsed_seconds=time.perf_counter() - started, raw_output=response.text,
                  used_relations=used_relations, evidence_ids=[item["id"] for item in evidence.items],
                  evidence_text=evidence.text)
    if parsed is None:
        log.error("answer failed: no valid JSON after %d call(s): %s; elapsed %.2fs", calls, error, common["elapsed_seconds"])
        return AnswerResult(status="failed", answer="", citations=[], unknown_ids=[], verified=False,
                            note=f"UNVERIFIED: no valid JSON from the model ({error})", **common)
    say("checking citations")
    resolved = resolve_citations(parsed.cited_ids, evidence.items)
    verified, note = _verdict(parsed, resolved)
    log.info("query complete: status=%s verified=%s cited=%s unknown=%s model_calls=%d prompt_tokens=%d completion_tokens=%d "
             "elapsed=%.2fs", parsed.status, verified, [c.passage_id for c in resolved.citations], resolved.unknown_ids, calls,
             prompt_tokens, completion_tokens, common["elapsed_seconds"])
    return AnswerResult(status=parsed.status, answer=parsed.answer, citations=resolved.citations,
                        unknown_ids=resolved.unknown_ids, verified=verified, note=note, **common)
