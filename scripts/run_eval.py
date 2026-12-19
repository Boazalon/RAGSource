"""Evaluation runner entry point (D-016).

Development trace (one development question, one method, at most 2 model requests and $0.02, from the protocol):
    HF_HUB_OFFLINE=1 uv run python -m scripts.run_eval --dev DQ3 --method graph --tracer local
Measured run (8 questions x 2 methods; refuses to start without --approved-by-student; NOT run during development):
    HF_HUB_OFFLINE=1 uv run python -m scripts.run_eval --measured --approved-by-student --tracer langfuse
Both modes first compare the live pipeline with eval/protocol.json and stop on any difference.
"""
import argparse
import inspect
import json
import logging
import os
import subprocess
import time
import uuid
from pathlib import Path

from ragsource.collection import load_collection
from ragsource.embeddings import MiniLMEmbedder
from ragsource.evaluation import (NullTracer, RecordingTracer, RunBudget, check_protocol, evaluate_question, live_settings,
                                  load_protocol, load_questions, record_as_dict, run_evaluation, totals)
from ragsource.graph import load_graph
from ragsource.graph_retrieve import GraphRetriever
from ragsource.index import load_index
from ragsource.llm import OpenRouterClient
from ragsource.retrieve import make_retriever
from ragsource.tokens import GEMMA_LABEL, load_gemma_counter
from scripts.live_smoke import key_info, load_env_file

log = logging.getLogger("run_eval")
ROOT = Path(__file__).resolve().parent.parent


def make_tracer(name):
    if name == "none":
        return NullTracer()
    if name == "local":
        return RecordingTracer()
    if name == "langfuse":
        try:
            from ragsource.langfuse_tracer import LangfuseTracer
        except ImportError as error:
            raise SystemExit(f"Langfuse tracer unavailable: {error}") from error
        return LangfuseTracer()
    raise SystemExit(f"unknown tracer {name!r}")


def build_engines(protocol, budget, api_key):
    """Both methods over one saved index/graph, one tokenizer and one client (counting through ``budget``)."""
    _, sha = load_collection(ROOT)
    index = load_index(ROOT / "index", {"collection_sha256": sha})
    graph = load_graph(ROOT / "index" / "graph.json", {"collection_sha256": sha})
    embedder, count = MiniLMEmbedder(), load_gemma_counter()
    k = protocol["evidence"]["candidates_per_question"]
    a = protocol["answering"]
    llm = OpenRouterClient(api_key=api_key, model=a["model"], timeout=a["timeout_seconds"],
                           max_retries=a["max_http_retries"], transport=budget.transport())
    graph_retriever = GraphRetriever(index, graph, embedder, k=k)
    common = {"llm": llm, "count_tokens": count, "tokenizer_label": GEMMA_LABEL}
    engines = {"rag": {"retrieve": make_retriever(index, embedder, k=k), **common},
               "graph": {"retrieve": graph_retriever, "trace_source": lambda: graph_retriever.last_trace, **common}}
    defaults = {name: p.default for name, p in inspect.signature(GraphRetriever.__init__).parameters.items()
                if p.default is not inspect.Parameter.empty}
    live = live_settings(model=llm.model, collection_sha256=sha, questions_path=ROOT / protocol["questions"]["file"],
                         graph_path=ROOT / "index" / "graph.json", graph_retriever_defaults={**defaults, "k": k},
                         evidence_limit=protocol["evidence"]["limit_tokens"], temperature=0,
                         max_tokens=500, max_http_retries=llm.max_retries, max_format_reasks=a["max_format_reasks"])
    return engines, live


def revision():
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return out.stdout.strip() + (" (uncommitted changes)" if dirty else "")


def balance(api_key):
    info = key_info(api_key)
    return {k: info.get(k) for k in ("usage", "limit", "limit_remaining")} if info else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dev", metavar="DQ_ID", help="one development question (DQ*)")
    mode.add_argument("--measured", action="store_true", help="the 16 measured runs")
    parser.add_argument("--method", choices=["rag", "graph"], default="graph", help="development mode only")
    parser.add_argument("--tracer", choices=["none", "local", "langfuse"], default="local")
    parser.add_argument("--approved-by-student", action="store_true", help="required for --measured")
    parser.add_argument("--out", help="result file (default under docs/evidence or eval/runs)")
    args = parser.parse_args(argv)
    if args.measured and not args.approved_by_student:
        raise SystemExit("the measured run needs the student's explicit approval: pass --approved-by-student")
    if args.dev and not args.dev.startswith("DQ"):
        raise SystemExit("--dev accepts development questions (DQ*) only")
    run_id = uuid.uuid4().hex[:8]
    (ROOT / "logs").mkdir(exist_ok=True)
    handler = logging.FileHandler(ROOT / "logs" / "eval.log", encoding="utf8")
    handler.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)s run={run_id} %(name)s %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger().addHandler(logging.StreamHandler())
    load_env_file(ROOT / ".env")
    api_key = os.environ["OPENROUTER_API_KEY"]
    protocol = load_protocol(ROOT / "eval" / "protocol.json")
    budget = RunBudget.from_protocol(protocol, "measured_run" if args.measured else "dev_trace")
    engines, live = build_engines(protocol, budget, api_key)
    problems = check_protocol(protocol, live)
    if problems:
        raise SystemExit("live pipeline differs from the frozen protocol:\n  " + "\n  ".join(problems))
    tracer = make_tracer(args.tracer)
    before, started = balance(api_key), time.perf_counter()
    log.info("start run=%s mode=%s protocol=%s revision=%s caps: %d requests, $%s; balance before: %s", run_id,
             "measured" if args.measured else f"dev {args.dev}/{args.method}", protocol["protocol_id"], revision(),
             budget.max_requests, budget.max_usd, before)
    if args.measured:
        records = run_evaluation(load_questions(ROOT / protocol["questions"]["file"]), engines, protocol, budget, tracer)
        default_out = ROOT / "eval" / "runs" / f"measured_{run_id}.json"
    else:
        question = next(q for q in load_questions(ROOT / "eval" / "dev_questions.json") if q["id"] == args.dev)
        e = engines[args.method]
        records = [evaluate_question(question, args.method, e["retrieve"], e["llm"], e["count_tokens"], e["tokenizer_label"],
                                     protocol, budget, tracer, e.get("trace_source"), run_id=run_id)]
        default_out = ROOT / "docs" / "evidence" / f"dev_trace_{args.dev}_{args.method}_{args.tracer}.json"
    tracer.flush()
    report = {"label": "live", "date": time.strftime("%Y-%m-%d"), "run_id": run_id, "revision": revision(),
              "protocol_id": protocol["protocol_id"], "mode": "measured" if args.measured else "development",
              "tracer": args.tracer, "wall_seconds": round(time.perf_counter() - started, 2),
              "balance_before": before, "balance_after": balance(api_key), "totals": totals(records),
              "records": [record_as_dict(r) for r in records]}
    if isinstance(tracer, RecordingTracer):
        report["local_trace"] = [{k: v for k, v in o.items() if k != "started"} for o in tracer.observations]
    text = json.dumps(report, indent=1, ensure_ascii=False, default=str)
    if api_key in text:
        raise SystemExit("refusing to write: the key appears in the report")
    out = Path(args.out) if args.out else default_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf8")
    for r in records:
        log.info("%s/%s outcome=%s status=%s verified=%s cited=%s requests=%d tokens=%s/%s cost=%s %.2fs trace=%s",
                 r.question_id, r.method, r.outcome, r.status, r.verified, [c["passage_id"] for c in r.citations],
                 r.http_requests, r.prompt_tokens, r.completion_tokens, r.estimated_cost_usd, r.elapsed_seconds, r.trace_id)
    log.info("report written to %s; totals %s", out, report["totals"])


if __name__ == "__main__":
    main()
