"""Read a trace back from Langfuse and compare it with the local run report (D-016, requirement M5a).

Checks that the trace is visible remotely with its three observations (question span, retrieval,
generation), that the generation input holds the question and every passage ID sent, that usage and the
cited IDs equal the local report, and that the code's citation score exists. Needs LANGFUSE_* in .env.
Run: uv run python -m scripts.verify_trace docs/evidence/dev_trace_DQ3_graph_langfuse.json
"""
import datetime as dt
import json
import sys
import time
from pathlib import Path

from scripts.live_smoke import load_env_file

ROOT = Path(__file__).resolve().parent.parent
FIELDS = "core,basic,time,io,metadata,model,usage"


def fetch(client, trace_id, attempts=8, wait=5):
    """Observations of the trace; ingestion is asynchronous, so poll until all three are there."""
    for attempt in range(attempts):
        now = dt.datetime.now(dt.timezone.utc)
        rows = client.api.observations.get_many(trace_id=trace_id, fields=FIELDS, limit=50,
                                                from_start_time=now - dt.timedelta(days=1),
                                                to_start_time=now + dt.timedelta(minutes=5)).data
        if len(rows) >= 3:
            return rows, attempt + 1
        time.sleep(wait)
    return rows, attempts


def check(record, rows, model="google/gemma-4-31b-it"):
    """Return (name, ok, detail) tuples comparing remote observations with the local record (a dict)."""
    by_type = {}
    for row in rows:
        by_type.setdefault(row.type, []).append(row)
    root, = by_type.get("SPAN", [None])
    retriever, = by_type.get("RETRIEVER", [None])
    generation, = by_type.get("GENERATION", [None])
    checks = [("three observations: span, retriever, generation", all([root, retriever, generation]), sorted(by_type))]
    if not all([root, retriever, generation]):
        return checks
    prompt = generation.input if isinstance(generation.input, str) else json.dumps(generation.input)
    out = json.loads(root.output) if isinstance(root.output, str) else root.output
    candidates = json.loads(retriever.output)["candidate_ids"] if isinstance(retriever.output, str) else retriever.output["candidate_ids"]
    usage = generation.usage_details or {}
    checks += [
        ("root span is the trace root", str(root.is_root_observation).lower() == "true" and not root.parent_observation_id, root.name),
        ("retriever and generation are children of the root", retriever.parent_observation_id == root.id == generation.parent_observation_id, ""),
        ("generation input holds the question", record["question"] in prompt, ""),
        ("generation input holds every passage ID sent", all(f"[{i}]" in prompt for i in record["evidence_ids"]),
         f"{len(record['evidence_ids'])} passages"),
        ("generation input holds the fixed instructions", "ONLY the evidence passages" in prompt, ""),
        ("every passage sent was a retrieval candidate", set(record["evidence_ids"]) <= set(candidates), f"{len(candidates)} candidates"),
        ("remote usage equals local usage", (usage.get("input"), usage.get("output")) == (record["prompt_tokens"], record["completion_tokens"]), usage),
        ("generation model is the frozen model", generation.model == model, generation.model),
        ("remote output equals the model's raw output", (generation.output or "").strip() == record["raw_output"].strip(), ""),
        ("root output has the cited IDs of the local record", out["cited_ids"] == [c["passage_id"] for c in record["citations"]], out["cited_ids"]),
        ("generation has a cost", (generation.cost_details or {}).get("total", 0) > 0, generation.cost_details),
    ]
    return checks


def check_linkage(items, record, dataset_id, run_name):
    """Compare experiment items read from Langfuse with the local record: exactly one item must point at this
    trace, belong to the dataset item of the question, to the expected run name and to the dataset."""
    mine = [i for i in items if i.trace_id == record["trace_id"]]
    one, = mine if len(mine) == 1 else (None,)
    checks = [("exactly one experiment item points at the trace", len(mine) == 1, len(mine))]
    if one is not None:
        checks += [("the item is the dataset item of the question", one.experiment_item_id == record["question_id"], one.experiment_item_id),
                   ("the item belongs to the linked dataset", one.experiment_dataset_id == dataset_id, one.experiment_dataset_id),
                   ("the item belongs to the run of this method", one.experiment_name == run_name, one.experiment_name),
                   ("the item shows the reference answer from the dataset", bool(one.expected_output), "present" if one.expected_output else "absent")]
    return checks


def fetch_linkage(client, run_name, attempts=8, wait=5):
    for attempt in range(attempts):
        now = dt.datetime.now(dt.timezone.utc)
        items = client.api.experiments.list_items(from_start_time=now - dt.timedelta(days=1), to_start_time=now + dt.timedelta(minutes=5),
                                                  experiment_name=run_name, limit=50).data
        if items:
            return items
        time.sleep(wait)
    return []


def main(path):
    load_env_file(ROOT / ".env")
    from langfuse import get_client

    client = get_client()
    report = json.loads(Path(path).read_text(encoding="utf8"))
    trace_id = report["records"][0]["trace_id"]
    rows, polls = fetch(client, trace_id)
    checks = check(report["records"][0], rows)
    scores = client.api.scores.get_many(trace_id=trace_id).data if hasattr(client.api.scores, "get_many") else []
    checks.append(("code citation score is stored on the trace", any(s.name == "citations_verified_by_code" for s in scores),
                   [(s.name, s.value) for s in scores]))
    for name, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail != "" else ""))
    out = ROOT / "docs" / "evidence" / f"remote_check_{Path(path).stem}.json"
    out.write_text(json.dumps({"label": "live", "date": time.strftime("%Y-%m-%d"), "trace_id": trace_id,
                               "host": __import__("os").environ.get("LANGFUSE_BASE_URL", ""), "polls": polls,
                               "checks": [{"check": n, "passed": ok, "detail": str(d)} for n, ok, d in checks]},
                              indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    print(f"saved {out.relative_to(ROOT)}")
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
