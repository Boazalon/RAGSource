"""Retrieval check on the DEVELOPMENT questions only (never the eight evaluation questions).

For each dev question: does the evidence block (top-30 retrieved, 2,000 Gemma tokens) contain the
passages that support the expected answer? Offline: local embedding model, saved index, no LLM.
Run: HF_HUB_OFFLINE=1 uv run python -m scripts.check_dev_retrieval
"""
import json
import logging
from pathlib import Path

from ragsource.embeddings import MiniLMEmbedder
from ragsource.evidence import build_evidence
from ragsource.index import load_index
from ragsource.retrieve import make_retriever
from ragsource.tokens import load_gemma_counter

log = logging.getLogger("check_dev_retrieval")
ROOT = Path(__file__).resolve().parent.parent


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    index, count = load_index(ROOT / "index", {}), load_gemma_counter()
    retrieve = make_retriever(index, MiniLMEmbedder(), k=30)
    questions = {q["id"]: q["question"] for q in json.loads((ROOT / "eval/dev_questions.json").read_text())["questions"]}
    hit_all = needed_total = found_total = 0
    for a in json.loads((ROOT / "eval/dev_expected_answers.json").read_text())["answers"]:
        needed = {i for s in a["supporting"] for i in s["passage_ids"]}
        ev = build_evidence(retrieve(questions[a["id"]]), count, 2000)
        sent = {i["id"] for i in ev.items}
        found = needed & sent
        needed_total += len(needed); found_total += len(found); hit_all += (needed <= sent)
        log.info("%s %-16s needed=%s found=%d/%d evidence=%d passages %d tok", a["id"], a["category"],
                 sorted(needed), len(found), len(needed), len(ev.items), ev.tokens)
    log.info("all supporting passages in evidence for %d/8 questions; %d/%d passages overall", hit_all, found_total, needed_total)


if __name__ == "__main__":
    main()
