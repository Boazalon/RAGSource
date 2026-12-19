"""One live smoke test on ONE development question (never an evaluation question).

Hard cap: 3 chat requests in total (retries and JSON re-asks included); no fallback model.
Balance is read before and after with the key-info endpoint (2 read-only GETs, not counted).
Run: HF_HUB_OFFLINE=1 uv run python -m scripts.live_smoke DQ1
"""
import json
import logging
import os
import sys
import urllib.request
from pathlib import Path

from ragsource.answer import answer_question
from ragsource.embeddings import MiniLMEmbedder
from ragsource.index import load_index
from ragsource.llm import LLMError, OpenRouterClient, urllib_transport
from ragsource.retrieve import make_retriever
from ragsource.tokens import GEMMA_LABEL, load_gemma_counter

log = logging.getLogger("live_smoke")
ROOT = Path(__file__).resolve().parent.parent
MAX_REQUESTS = 2  # student cap for the paid run, retries and JSON re-asks included
SPEND_ALLOWANCE = 0.02  # USD
# Manually selected order (D-011). The second model has the identical tokenizer.json (same SHA-256).
MODELS = [sys.argv[2]] if len(sys.argv) > 2 else ["google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free"]


def load_env_file(path):
    for line in Path(path).read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            value = value.strip().strip('"\'')  # .env values may be quoted
            if value:
                os.environ.setdefault(name.strip(), value)


def key_info(api_key):
    """Remaining credit info for this key, or None when unavailable."""
    request = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response).get("data")
    except Exception as error:  # report as unavailable, never as zero
        log.warning("balance unavailable: %s", type(error).__name__)
        return None


class CappedTransport:
    def __init__(self):
        self.requests = 0

    def __call__(self, url, headers, body, timeout):
        if self.requests >= MAX_REQUESTS:
            raise RuntimeError(f"request cap of {MAX_REQUESTS} reached")
        self.requests += 1
        return urllib_transport(url, headers, body, timeout)


def pricing(model):
    """(prompt, completion) USD per token from the public model list, or None when unavailable."""
    try:
        with urllib.request.urlopen("https://openrouter.ai/api/v1/models", timeout=30) as response:
            for m in json.load(response)["data"]:
                if m["id"] == model:
                    return float(m["pricing"]["prompt"]), float(m["pricing"]["completion"])
    except Exception as error:
        log.warning("pricing unavailable: %s", type(error).__name__)
    return None


def show(label, info):
    keys = ("usage", "limit", "limit_remaining", "is_free_tier")
    log.info("%s: %s", label, {k: (info or {}).get(k, "unavailable") for k in keys} if info else "unavailable")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    qid = sys.argv[1] if len(sys.argv) > 1 else "DQ1"
    if not qid.startswith("DQ"):
        raise SystemExit("only development questions (DQ*) are allowed here")
    load_env_file(ROOT / ".env")
    api_key = os.environ["OPENROUTER_API_KEY"]
    question = next(q["question"] for q in json.loads((ROOT / "eval/dev_questions.json").read_text())["questions"] if q["id"] == qid)
    expected = next(a for a in json.loads((ROOT / "eval/dev_expected_answers.json").read_text())["answers"] if a["id"] == qid)
    before = key_info(api_key)
    show("balance before", before)
    transport = CappedTransport()
    retrieve = make_retriever(load_index(ROOT / "index", {}), MiniLMEmbedder(), k=30)
    count = load_gemma_counter()
    result = None
    for model in MODELS:  # next model only after a 429 from the previous one; never automatic beyond this list
        llm = OpenRouterClient(api_key=api_key, model=model, transport=transport, max_retries=0)
        try:
            result = answer_question(question, retrieve, llm, count, GEMMA_LABEL, max_format_retries=1)
            break
        except (LLMError, RuntimeError) as error:
            log.error("model %s failed: %s | status=%s retry_after=%s elapsed=%s attempts=%s (chat requests so far: %d)",
                      model, error, getattr(error, "status", "unavailable"),
                      getattr(error, "retry_after", None) if getattr(error, "retry_after", None) is not None else "unavailable",
                      f"{error.elapsed:.2f}s" if getattr(error, "elapsed", None) is not None else "unavailable",
                      getattr(error, "attempts", "unavailable"), transport.requests)
            if getattr(error, "status", None) != 429:
                break
    show("balance after", key_info(api_key))
    log.info("chat requests sent: %d (cap %d)", transport.requests, MAX_REQUESTS)
    if result:
        log.info("question %s: %s", qid, question)
        log.info("model=%s status=%s verified=%s note=%s", result.model, result.status, result.verified, result.note)
        log.info("answer: %s", result.answer)
        log.info("usage: prompt_tokens=%s completion_tokens=%s (provider-reported; ours: evidence=%d/%d %s)",
                 result.prompt_tokens or "unavailable", result.completion_tokens or "unavailable",
                 result.evidence_tokens, result.evidence_limit, result.tokenizer)
        log.info("elapsed=%.2fs model_calls=%d", result.elapsed_seconds, result.model_calls)
        price = pricing(result.model.split(":")[0] if False else MODELS[0])
        if price and result.prompt_tokens:
            cost = result.prompt_tokens * price[0] + result.completion_tokens * price[1]
            log.info("estimated cost from usage x listed price: $%.6f (allowance $%.2f)", cost, SPEND_ALLOWANCE)
        else:
            log.info("estimated cost: unavailable")
        log.info("cited=%s unknown=%s expected supporting=%s", [c.passage_id for c in result.citations],
                 result.unknown_ids, [i for s in expected["supporting"] for i in s["passage_ids"]])
        for c in result.citations:
            log.info("citation %s %s :: %s", c.passage_id, c.source_url, c.text[:300].replace("\n", " "))
        log.info("raw model output: %s", result.raw_output[:600].replace("\n", " "))
        log.info("key leaked in output? %s", api_key in json.dumps(result.__dict__, default=str))


if __name__ == "__main__":
    main()
