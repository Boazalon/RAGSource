"""Upload the eight evaluation questions to Langfuse as a dataset, then read them back and compare (D-016).

Item id = question id, so repeating the upload updates the same items. The prompt side never sees this
data: the runner reads questions from the local file only. Needs LANGFUSE_* keys in .env.
Run: uv run python -m scripts.upload_dataset            (upload, then verify)
     uv run python -m scripts.upload_dataset --verify   (read back and compare only)
"""
import argparse
import json
import logging
import sys
from pathlib import Path

from ragsource.evaluation import load_protocol, load_questions
from scripts.live_smoke import load_env_file

log = logging.getLogger("upload_dataset")
ROOT = Path(__file__).resolve().parent.parent


def dataset_name(protocol):
    return f"ragsource-{protocol['protocol_id']}"


def build_items(questions, answers, protocol):
    """One dataset item per question. ``input`` holds the question only; reference data sits in
    ``expected_output`` and ``metadata`` for the human judge."""
    by_id = {a["id"]: a for a in answers}
    if set(by_id) != {q["id"] for q in questions}:
        raise ValueError("questions and reference answers do not cover the same ids")
    return [{"id": q["id"], "input": {"question": q["question"]},
             "expected_output": {"expected_answer": by_id[q["id"]]["expected_answer"],
                                 "supporting_passage_ids": sorted({i for s in by_id[q["id"]]["supporting"] for i in s["passage_ids"]})},
             "metadata": {"category": q["category"], "protocol_id": protocol["protocol_id"],
                          "collection_sha256": protocol["collection_sha256"]}}
            for q in questions]


def compare(expected_items, remote_items):
    """List the differences between what should be in Langfuse and what was read back."""
    remote = {item.id: item for item in remote_items}
    problems = [f"missing remotely: {i['id']}" for i in expected_items if i["id"] not in remote]
    problems += [f"unexpected remotely: {i}" for i in remote if i not in {e["id"] for e in expected_items}]
    for item in expected_items:
        r = remote.get(item["id"])
        if r is not None:
            for field in ("input", "expected_output", "metadata"):
                if getattr(r, field) != item[field]:
                    problems.append(f"{item['id']}.{field} differs")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verify", action="store_true", help="read back and compare, upload nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    load_env_file(ROOT / ".env")
    from langfuse import get_client

    protocol = load_protocol(ROOT / "eval" / "protocol.json")
    questions = load_questions(ROOT / protocol["questions"]["file"])
    answers = json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text(encoding="utf8"))["answers"]
    items, name = build_items(questions, answers, protocol), dataset_name(protocol)
    client = get_client()
    if not client.auth_check():
        raise SystemExit("Langfuse authentication failed: check LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_HOST")
    if not args.verify:
        client.create_dataset(name=name, description="Eight evaluation questions with reference answers (D-005, D-016)",
                              metadata={"protocol_id": protocol["protocol_id"]})
        for item in items:
            client.create_dataset_item(dataset_name=name, **item)
        log.info("uploaded %d items to dataset %s", len(items), name)
    remote = client.get_dataset(name)
    problems = compare(items, remote.items)
    log.info("read back %d items from %s; differences: %s", len(remote.items), name, problems or "none")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
