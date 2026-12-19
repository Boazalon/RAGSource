"""Graph extraction feasibility test: 3 stored passages in ONE request, validated strictly (D-014).

Hard caps: 2 chat requests in total (the second only as a re-ask after a malformed top-level
structure), no retries, no fallback model, estimated spend allowance $0.01. Uses no evaluation
question and no expected answer. Writes docs/evidence/graph_feasibility.json.
Run: HF_HUB_OFFLINE=1 uv run python -m scripts.graph_feasibility
"""
import json
import logging
import os
import subprocess
from datetime import date
from pathlib import Path

from ragsource.graph_extract import (ExtractionFormatError, build_messages, parse_json, validate_extraction)
from ragsource.llm import LLMError, OpenRouterClient
from scripts.live_smoke import CappedTransport, key_info, load_env_file

log = logging.getLogger("graph_feasibility")
ROOT = Path(__file__).resolve().parent.parent
MODEL = "google/gemma-4-31b-it"
PRICE_PROMPT, PRICE_COMPLETION = 0.0000002, 0.0000004  # USD per token, listed price read 2026-12-19 (D-013)
PASSAGE_IDS = ["D03-P14", "D04-P10", "D07-P9"]  # three documents; D03/D04 share SV40 large T, p53 and RB
ALLOWANCE = 0.01
MAX_TOKENS = 3000


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    load_env_file(ROOT / ".env")
    api_key = os.environ["OPENROUTER_API_KEY"]
    stored = {p["id"]: p for p in json.loads((ROOT / "index/passages.json").read_text())}
    passages = [stored[i] for i in PASSAGE_IDS]
    texts = {p["id"]: p["text"] for p in passages}
    before = key_info(api_key)
    log.info("balance before: %s", before and {k: before.get(k) for k in ("usage", "limit", "limit_remaining")})
    transport = CappedTransport()
    llm = OpenRouterClient(api_key=api_key, model=MODEL, transport=transport, max_retries=0, timeout=120)
    messages = build_messages(passages)
    attempts, report, error_note = [], None, ""
    for _ in range(2):
        try:
            response = llm.complete(messages, max_tokens=MAX_TOKENS)
        except (LLMError, RuntimeError) as error:
            log.error("model call failed: %s (status=%s)", error, getattr(error, "status", "unavailable"))
            error_note = str(error)
            break
        attempts.append({"prompt_tokens": response.prompt_tokens, "completion_tokens": response.completion_tokens,
                         "elapsed_seconds": round(response.elapsed_seconds, 2), "raw_output": response.text})
        try:
            report = validate_extraction(parse_json(response.text), texts)
            break
        except ExtractionFormatError as problem:
            error_note = str(problem)
            log.warning("output rejected at top level: %s", problem)
            messages = messages + [{"role": "assistant", "content": response.text},
                                   {"role": "user", "content": f"Invalid format ({problem}). Reply with the JSON object only."}]
    after = key_info(api_key)
    log.info("balance after: %s", after and {k: after.get(k) for k in ("usage", "limit", "limit_remaining")})
    prompt = sum(a["prompt_tokens"] for a in attempts)
    completion = sum(a["completion_tokens"] for a in attempts)
    cost = prompt * PRICE_PROMPT + completion * PRICE_COMPLETION
    result = {
        "label": "live", "date": str(date.today()), "model": MODEL,
        "revision": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                   cwd=ROOT).stdout.strip(),
        "settings": {"temperature": 0, "max_tokens": MAX_TOKENS, "passage_ids": PASSAGE_IDS, "max_requests": 2,
                     "allowance_usd": ALLOWANCE},
        "chat_requests": transport.requests, "attempts": attempts, "error": error_note,
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "estimated_cost_usd": round(cost, 6),
                  "price_source": "listed price per token (D-013); real charge unavailable until provider usage updates"},
        "balance_before": before and {k: before.get(k) for k in ("usage", "limit_remaining")},
        "balance_after": after and {k: after.get(k) for k in ("usage", "limit_remaining")},
        "key_in_output": api_key in json.dumps(attempts),
    }
    if report:
        result["proposed"] = {"entities": report.proposed_entities, "relations": report.proposed_relations}
        result["accepted"] = {pid: {"entities": g.entities, "relations": g.relations}
                              for pid, g in report.accepted.items()}
        result["rejected"] = report.rejected
        result["missing_passages"] = report.missing_passages
    out = ROOT / "docs/evidence/graph_feasibility.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    log.info("requests=%d prompt=%d completion=%d estimated cost $%.6f (allowance $%.2f)", transport.requests,
             prompt, completion, cost, ALLOWANCE)
    if report:
        log.info("proposed %d entities / %d relations; rejected %d; missing %s", report.proposed_entities,
                 report.proposed_relations, len(report.rejected), report.missing_passages)
    log.info("saved %s", out)


if __name__ == "__main__":
    main()
