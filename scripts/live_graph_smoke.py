"""One live GraphRAG answer on ONE development question (never an evaluation question).

Hard caps: 2 chat requests (JSON re-ask included), no retries, $0.02 estimated; the paid model of D-013,
no fallback. Balance is read before and after (read-only GETs, not counted as chat requests).
Run: HF_HUB_OFFLINE=1 uv run python -m scripts.live_graph_smoke DQ3
"""
import json
import logging
import os
import sys
from dataclasses import replace

from ragsource.answer import answer_question
from ragsource.collection import load_collection
from ragsource.embeddings import MiniLMEmbedder
from ragsource.graph import load_graph
from ragsource.graph_retrieve import GraphRetriever
from ragsource.index import load_index
from ragsource.llm import OpenRouterClient
from ragsource.tokens import GEMMA_LABEL, load_gemma_counter
from scripts.build_graph import MODEL, PRICE_COMPLETION, PRICE_PROMPT, ROOT
from scripts.live_smoke import CappedTransport, key_info, load_env_file

log = logging.getLogger("live_graph_smoke")
ALLOWANCE = 0.02


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    qid = sys.argv[1] if len(sys.argv) > 1 else "DQ3"
    if not qid.startswith("DQ"):
        raise SystemExit("only development questions (DQ*) are allowed here")
    load_env_file(ROOT / ".env")
    api_key = os.environ["OPENROUTER_API_KEY"]
    question = next(q["question"] for q in json.loads((ROOT / "eval/dev_questions.json").read_text())["questions"] if q["id"] == qid)
    expected = next(a for a in json.loads((ROOT / "eval/dev_expected_answers.json").read_text())["answers"] if a["id"] == qid)
    _, sha = load_collection(ROOT)
    index = load_index(ROOT / "index", {"collection_sha256": sha})
    graph = load_graph(ROOT / "index/graph.json", {"collection_sha256": sha})
    retriever = GraphRetriever(index, graph, MiniLMEmbedder(), k=30)
    before = key_info(api_key)
    log.info("balance before: %s", before and {k: before.get(k) for k in ("usage", "limit_remaining")})
    transport = CappedTransport()  # cap of 2 requests
    llm = OpenRouterClient(api_key=api_key, model=MODEL, transport=transport, max_retries=0, timeout=90)
    result = replace(answer_question(question, retriever, llm, load_gemma_counter(), GEMMA_LABEL, max_format_retries=1),
                     graph_trace=retriever.last_trace)
    after = key_info(api_key)
    log.info("balance after: %s", after and {k: after.get(k) for k in ("usage", "limit_remaining")})
    cost = result.prompt_tokens * PRICE_PROMPT + result.completion_tokens * PRICE_COMPLETION
    log.info("chat requests: %d (cap 2); model=%s; prompt=%d completion=%d; estimated cost $%.6f (allowance $%.2f); %.2fs",
             transport.requests, result.model, result.prompt_tokens, result.completion_tokens, cost, ALLOWANCE,
             result.elapsed_seconds)
    log.info("question %s: %s", qid, question)
    log.info("status=%s verified=%s note=%s", result.status, result.verified, result.note)
    log.info("answer: %s", result.answer)
    log.info("evidence %d/%d tokens (%s); passages sent: %s", result.evidence_tokens, result.evidence_limit, result.tokenizer,
             len([1 for _ in result.used_relations]) and "see relations" or "no relations")
    log.info("linked entities: %s", [(s["name"], s["how"]) for s in result.graph_trace["seeds"]])
    for r in result.used_relations:
        log.info("relation shown %s  %s  [%s]", r["edge_id"], r["text"], r["passage_id"])
    log.info("cited=%s unknown=%s expected supporting=%s", [c.passage_id for c in result.citations], result.unknown_ids,
             sorted(i for s in expected["supporting"] for i in s["passage_ids"]))
    for c in result.citations:
        log.info("citation %s :: %s", c.passage_id, c.text[:240].replace("\n", " "))
    log.info("raw model output: %s", result.raw_output[:700].replace("\n", " "))
    log.info("key in result? %s", api_key in json.dumps(result.__dict__, default=str))


if __name__ == "__main__":
    main()
