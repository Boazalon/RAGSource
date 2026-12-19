"""Evaluation runner entry point (D-016).

Development trace (one development question, one method, at most 2 model requests and $0.02, from the protocol):
    HF_HUB_OFFLINE=1 uv run python -m scripts.run_eval --dev DQ3 --method graph --tracer local
Measured run (8 questions x 2 methods; needs --approved-by-student and --tracer langfuse; traces are linked to the dataset
items; after the FIRST run the trace and its link are read back from Langfuse and the run stops if they are wrong):
    HF_HUB_OFFLINE=1 uv run python -m scripts.run_eval --measured --approved-by-student --tracer langfuse
Resume an interrupted measured run without repeating finished runs (the caps count the earlier usage):
    ... --measured --approved-by-student --tracer langfuse --resume eval/runs/measured_<run>.jsonl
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
                                  load_protocol, load_questions, record_as_dict, resume_state, run_evaluation, totals)
from ragsource.evaluation import RunRecord
from ragsource.graph import load_graph
from ragsource.graph_retrieve import GraphRetriever
from ragsource.index import load_index
from ragsource.llm import OpenRouterClient
from ragsource.retrieve import make_retriever
from ragsource.tokens import GEMMA_LABEL, load_gemma_counter
from scripts import verify_trace
from scripts.live_smoke import key_info, load_env_file
from scripts.upload_dataset import build_items, compare, dataset_name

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


def link_dataset(tracer, protocol, questions, run_id):
    """Check the remote dataset against the local data, then link the tracer to its items (one run per method)."""
    answers = json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text(encoding="utf8"))["answers"]
    dataset = tracer.client.get_dataset(dataset_name(protocol))
    problems = compare(build_items(questions, answers, protocol), dataset.items)
    if problems:
        raise SystemExit("remote dataset differs from the local data: " + "; ".join(problems))
    run_names = {m: f"measured-{protocol['protocol_id']}-{m}-{run_id}" for m in protocol["methods"]}
    tracer.link_to_dataset(dataset.id, tracer.client._get_project_id(), [item.id for item in dataset.items], run_names)
    log.info("linked to dataset %s (%d items); runs: %s", dataset.name, len(dataset.items), run_names)
    return dataset, run_names


def first_trace_checkpoint(tracer, record, dataset, run_names):
    """Read the first measured trace and its dataset link back from Langfuse; stop the whole run if they are wrong.
    The record itself is already saved and is never rerun. A run that did not produce an answer is checked for
    structure and link only (it has no usage or output to compare)."""
    tracer.flush()
    local = record_as_dict(record)
    rows, _ = verify_trace.fetch(tracer.client, record.trace_id)
    checks = verify_trace.check(local, rows)
    if record.outcome != "answered":
        checks = checks[:3]
    run_name = run_names[record.method]
    checks += verify_trace.check_linkage(verify_trace.fetch_linkage(tracer.client, run_name), local, dataset.id, run_name)
    out = ROOT / "docs" / "evidence" / f"measured_first_trace_check_{record.run_id}.json"
    out.write_text(json.dumps({"label": "live", "date": time.strftime("%Y-%m-%d"), "trace_id": record.trace_id,
                               "question": record.question_id, "method": record.method, "run_name": run_name,
                               "checks": [{"check": n, "passed": ok, "detail": str(d)} for n, ok, d in checks]},
                              indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    for name, ok, detail in checks:
        log.info("first-trace check %s: %s %s", "PASS" if ok else "FAIL", name, detail)
    if not all(ok for _, ok, _ in checks):
        raise SystemExit(f"first measured trace failed remote verification (see {out.name}); the run is stopped. "
                         "Its record is saved; fix the check and continue with --resume, do not rerun it.")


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
    parser.add_argument("--resume", metavar="JSONL", help="measured mode: continue an interrupted run from its saved records")
    args = parser.parse_args(argv)
    if args.measured and not args.approved_by_student:
        raise SystemExit("the measured run needs the student's explicit approval: pass --approved-by-student")
    if args.dev and not args.dev.startswith("DQ"):
        raise SystemExit("--dev accepts development questions (DQ*) only")
    if args.measured and args.tracer != "langfuse":
        raise SystemExit("the measured run must be traced and linked in Langfuse: pass --tracer langfuse")
    saved = [json.loads(line) for line in Path(args.resume).read_text().splitlines()] if args.resume else []
    run_id = saved[0]["run_id"] if saved else uuid.uuid4().hex[:8]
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
    skip = resume_state(saved, budget) if saved else set()
    tracer = make_tracer(args.tracer)
    before, started = balance(api_key), time.perf_counter()
    log.info("start run=%s mode=%s protocol=%s revision=%s caps: %d requests, $%s; balance before: %s", run_id,
             "measured" if args.measured else f"dev {args.dev}/{args.method}", protocol["protocol_id"], revision(),
             budget.max_requests, budget.max_usd, before)
    if args.measured:
        questions = load_questions(ROOT / protocol["questions"]["file"])
        dataset, run_names = link_dataset(tracer, protocol, questions, run_id)
        first_check = ROOT / "docs" / "evidence" / f"measured_first_trace_check_{run_id}.json"
        if saved and not first_check.exists():  # the earlier run stopped at its checkpoint: verify that trace before going on
            first_trace_checkpoint(tracer, RunRecord(**saved[0]), dataset, run_names)
        runs = ROOT / "eval" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        jsonl = runs / f"measured_{run_id}.jsonl"

        def sink(record):  # every record is on disk before the next run starts
            with jsonl.open("a", encoding="utf8") as handle:
                handle.write(json.dumps(record_as_dict(record), ensure_ascii=False, default=str) + "\n")

        records = run_evaluation(questions, engines, protocol, budget, tracer, sink=sink, run_id=run_id, skip=skip,
                                 checkpoint=None if saved else lambda r: first_trace_checkpoint(tracer, r, dataset, run_names))
        default_out = runs / f"measured_{run_id}.json"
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
    if args.measured:
        report.update(dataset=dataset.name, run_names=run_names, resumed_from=args.resume,
                      trace_urls={f"{r.question_id}/{r.method}": tracer.trace_url(r.trace_id) for r in records if r.trace_id})
    if isinstance(tracer, RecordingTracer):
        report["local_trace"] = [{k: v for k, v in o.items() if k != "started"} for o in tracer.observations]
    text = json.dumps(report, indent=1, ensure_ascii=False, default=str)
    if api_key in text:
        raise SystemExit("refusing to write: the key appears in the report")
    out = Path(args.out) if args.out else default_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf8")
    if saved:
        records = [RunRecord(**r) for r in saved] + records  # earlier records first, as run
    for r in records:
        log.info("%s/%s outcome=%s status=%s verified=%s cited=%s requests=%d tokens=%s/%s cost=%s %.2fs trace=%s",
                 r.question_id, r.method, r.outcome, r.status, r.verified, [c["passage_id"] for c in r.citations],
                 r.http_requests, r.prompt_tokens, r.completion_tokens, r.estimated_cost_usd, r.elapsed_seconds, r.trace_id)
    log.info("report written to %s; totals %s", out, report["totals"])


if __name__ == "__main__":
    main()
