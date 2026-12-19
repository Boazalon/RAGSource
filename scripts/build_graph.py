"""Build the entity-relation graph with the answering model (D-014), pilot first.

Pilot (one request, $0.01 cap), then the full build (batch of 3 passages, at most 60 requests
including retries and single-passage fallbacks, $0.10 cap). Both are resumable and write their
evidence to docs/evidence/. No evaluation question or expected answer is read.

Pilot pass criteria for the final pilot (prompt version 3), fixed before the run:
  1. valid top-level JSON, an object for every passage, 0 unknown passage IDs, 0 non-verbatim quotes;
  2. reading every accepted relation against its passage: 0 materially misleading ones (reversed direction,
     lost negation or restraint, lost qualifier, wrong entity). Awkward labels and lost true relations are
     recorded as limitations and do not fail the pilot;
  3. estimated cost at most $0.01.
A failed pilot is not repeated automatically.

Run: HF_HUB_OFFLINE=1 uv run python -m scripts.build_graph --pilot
     HF_HUB_OFFLINE=1 uv run python -m scripts.build_graph --full
"""
import argparse
import json
import logging
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from ragsource.collection import load_collection
from ragsource.graph import apply_exclusions, merge_extractions, plan_batches, prompt_sha256, save_graph
from ragsource.graph_extract import (INSTRUCTIONS, PROMPT_VERSION, ExtractionFormatError, build_messages,
                                     parse_json, validate_extraction)
from ragsource.llm import LLMError, OpenRouterClient, urllib_transport
from scripts.live_smoke import key_info, load_env_file

log = logging.getLogger("build_graph")
ROOT = Path(__file__).resolve().parent.parent
MODEL = "google/gemma-4-31b-it"
PRICE_PROMPT, PRICE_COMPLETION = 0.0000002, 0.0000004  # USD per token, listed price (D-013)
MAX_TOKENS = 4000
WORST_CASE_CALL = 1200 * PRICE_PROMPT + MAX_TOKENS * PRICE_COMPLETION  # used before each call
PILOT_IDS = ["D03-P14", "D04-P10", "D07-P9"]
SETTINGS = {
    "pilot": {"requests": 2, "usd": 0.01, "evidence": f"docs/evidence/graph_pilot_v{PROMPT_VERSION}.json"},
    "full": {"requests": 60, "usd": 0.10, "evidence": "docs/evidence/graph_build.json"},
}


class BudgetStop(Exception):
    """A request or cost cap would be exceeded by the next call."""


class Run:
    """Counts every request and every estimated dollar; refuses a call that could break a cap."""

    def __init__(self, mode, api_key, state):
        self.cap = SETTINGS[mode]
        self.state = state
        self.llm = OpenRouterClient(api_key=api_key, model=MODEL, transport=self._transport, max_retries=0,
                                    timeout=120)

    def _transport(self, url, headers, body, timeout):
        if self.state["requests"] >= self.cap["requests"]:
            raise BudgetStop(f"request cap {self.cap['requests']} reached")
        if self.state["estimated_usd"] + WORST_CASE_CALL > self.cap["usd"]:
            raise BudgetStop(f"cost cap ${self.cap['usd']} would be exceeded")
        self.state["requests"] += 1
        return urllib_transport(url, headers, body, timeout)

    def call(self, passages):
        texts = {p["id"]: p["text"] for p in passages}
        entry = {"passage_ids": list(texts), "status": "", "raw_output": "", "prompt_tokens": 0,
                 "completion_tokens": 0, "elapsed_seconds": 0.0, "error": ""}
        self.state["calls"].append(entry)
        try:
            response = self.llm.complete(build_messages(passages), max_tokens=MAX_TOKENS)
        except LLMError as error:
            entry.update(status="call_failed", error=str(error)[:300])
            log.error("call failed for %s: %s", list(texts), error)
            return entry, None
        entry.update(raw_output=response.text, prompt_tokens=response.prompt_tokens,
                     completion_tokens=response.completion_tokens, elapsed_seconds=round(response.elapsed_seconds, 2))
        self.state["estimated_usd"] += response.prompt_tokens * PRICE_PROMPT + response.completion_tokens * PRICE_COMPLETION
        try:
            report = validate_extraction(parse_json(response.text), texts)
        except ExtractionFormatError as problem:
            entry.update(status="malformed", error=str(problem))
            log.warning("malformed output for %s: %s", list(texts), problem)
            return entry, None
        entry["status"] = "ok"
        return entry, report


def store(state, report, entry):
    """Keep what was accepted for each passage that actually got an object back."""
    for pid, graph in report.accepted.items():
        state["passages"][pid] = {"entities": graph.entities, "relations": graph.relations, "call": len(state["calls"])}
    state["rejected"].extend(report.rejected)
    entry["proposed"] = {"entities": report.proposed_entities, "relations": report.proposed_relations}


def new_state(mode, collection_sha):
    return {"meta": {"label": "live", "mode": mode, "model": MODEL, "prompt_version": PROMPT_VERSION,
                     "prompt_sha256": prompt_sha256(INSTRUCTIONS), "collection_sha256": collection_sha,
                     "max_tokens": MAX_TOKENS, "temperature": 0, "batch_size": 3,
                     "caps": SETTINGS[mode], "price_per_token": [PRICE_PROMPT, PRICE_COMPLETION],
                     "price_note": "listed price; real charge unavailable until provider usage updates",
                     "started": date.today().isoformat()},
            "requests": 0, "estimated_usd": 0.0, "calls": [], "passages": {}, "rejected": [], "failed": {},
            "stopped_by": ""}


def revision():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()


def write(state, path):
    state["estimated_usd"] = round(state["estimated_usd"], 6)
    state["meta"]["revision"] = revision()
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf8")


def run_pilot(run, passages, state):
    entry, report = run.call([p for p in passages if p["id"] in PILOT_IDS])
    if report:
        store(state, report, entry)
        state["missing"] = report.missing_passages


def run_full(run, passages, state, evidence_path):
    consecutive_errors = 0
    for batch in plan_batches(passages, 3):
        todo = [p for p in batch if p["id"] not in state["passages"] and p["id"] not in state["failed"]]
        if not todo:
            continue
        attempts = [todo]  # whole batch first, then the passages it did not resolve, one request each
        for group in attempts:
            entry, report = run.call(group)
            if report:
                consecutive_errors = 0
                store(state, report, entry)
                if len(group) > 1:
                    attempts.extend([[p] for p in group if p["id"] not in state["passages"]])
                else:
                    for p in group:
                        if p["id"] not in state["passages"]:
                            state["failed"][p["id"]] = "no object returned for this passage"
            else:
                consecutive_errors += 1
                if len(group) > 1:
                    attempts.extend([[p] for p in group])
                else:
                    state["failed"][group[0]["id"]] = entry["status"] + ": " + entry["error"][:150]
                if consecutive_errors >= 4:
                    raise BudgetStop("4 failed calls in a row: provider unavailable, stopping")
        write(state, evidence_path)
        log.info("batch %s done: requests=%d spent=$%.5f passages=%d failed=%d", [p["id"] for p in batch],
                 state["requests"], state["estimated_usd"], len(state["passages"]), len(state["failed"]))


EXCLUSIONS = ROOT / "docs/evidence/graph_exclusions.json"


def merge_and_save(state, collection_sha):
    """Merge saved extractions (minus reviewed exclusions) and write index/graph.json. No API call."""
    exclusions = json.loads(EXCLUSIONS.read_text(encoding="utf8"))["excluded"] if EXCLUSIONS.exists() else []
    extractions, unmatched = apply_exclusions(state["passages"], exclusions)
    if unmatched:
        raise SystemExit(f"exclusions that match no saved relation: {unmatched}")
    graph = merge_extractions(extractions)
    meta = {"collection_sha256": collection_sha, "model": MODEL, "prompt_sha256": state["meta"]["prompt_sha256"],
            "prompt_version": PROMPT_VERSION, "n_passages_extracted": len(state["passages"]),
            "passages_failed": sorted(state["failed"]), "dropped_self_loops": graph["dropped_self_loops"],
            "excluded_relations": len(exclusions), "requests": state["requests"],
            "estimated_usd": state["estimated_usd"], "built_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (ROOT / "index").mkdir(exist_ok=True)
    save_graph(ROOT / "index/graph.json", graph, meta)
    log.info("graph saved: %d nodes, %d edges (%d relations excluded after review)", len(graph["nodes"]),
             len(graph["edges"]), len(exclusions))
    return graph


def merge_only():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    _, collection_sha = load_collection(ROOT)
    state = json.loads((ROOT / SETTINGS["full"]["evidence"]).read_text(encoding="utf8"))
    merge_and_save(state, collection_sha)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pilot", action="store_true")
    mode.add_argument("--full", action="store_true")
    mode.add_argument("--merge-only", action="store_true", help="re-merge saved evidence offline (no API call)")
    args = parser.parse_args()
    if args.merge_only:
        return merge_only()
    mode = "pilot" if args.pilot else "full"
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(ROOT / "logs/graph_build.log")])
    load_env_file(ROOT / ".env")
    api_key = os.environ["OPENROUTER_API_KEY"]
    _, collection_sha = load_collection(ROOT)
    passages = json.loads((ROOT / "index/passages.json").read_text(encoding="utf8"))
    evidence_path = ROOT / SETTINGS[mode]["evidence"]
    state = new_state(mode, collection_sha)
    if mode == "full" and evidence_path.exists():  # resume: keep finished passages and the request count
        saved = json.loads(evidence_path.read_text(encoding="utf8"))
        if saved["meta"]["prompt_sha256"] == state["meta"]["prompt_sha256"] and saved["meta"]["collection_sha256"] == collection_sha:
            state = saved
            state["failed"] = {}  # failed passages get one more chance only if the request cap allows
            log.info("resuming: %d passages done, %d requests, $%.5f already counted", len(state["passages"]),
                     state["requests"], state["estimated_usd"])
        else:
            raise SystemExit("saved evidence belongs to another prompt or collection; move it away on purpose")
    before = key_info(api_key)
    state["balance_before"] = state.get("balance_before") or (before and {k: before.get(k) for k in ("usage", "limit_remaining")})
    run, started = Run(mode, api_key, state), time.perf_counter()
    try:
        run_pilot(run, passages, state) if mode == "pilot" else run_full(run, passages, state, evidence_path)
    except BudgetStop as stop:
        state["stopped_by"] = str(stop)
        log.error("stopped: %s", stop)
    after = key_info(api_key)
    state["balance_after"] = after and {k: after.get(k) for k in ("usage", "limit_remaining")}
    state["elapsed_seconds"] = round(state.get("elapsed_seconds", 0) + time.perf_counter() - started, 1)
    state["key_in_evidence"] = api_key in json.dumps(state)
    write(state, evidence_path)
    log.info("%s: requests=%d estimated $%.5f passages=%d failed=%s stopped_by=%r", mode, state["requests"],
             state["estimated_usd"], len(state["passages"]), state["failed"], state["stopped_by"])
    if mode == "full":
        merge_and_save(state, collection_sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
