"""Offline consistency checks for the evaluation data (M1c-M1e). No network, no LLM.

Run:  python3 scripts/check_eval_data.py
Checks structure, categories, collection hash, that multi-document questions need
terms found in only one of their required documents, that every quoted passage occurs
exactly once in its section of the saved document, and that expected answers
stay out of the question files and the document texts.
"""
import hashlib, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATS = {"direct": 2, "multi_document": 2, "unclear_or_conflicting": 2, "absent": 2}
errors = []


def err(msg):
    errors.append(msg)


def load(p):
    return json.loads((ROOT / p).read_text(encoding="utf8"))


def sections(text):
    """Map heading text -> body; '' holds the text before the first heading."""
    out, cur = {"": []}, ""
    for line in text.splitlines():
        m = re.match(r"^#+\s*(.+?)\s*$", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, [])
        else:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


manifest = load("data/manifest.json")
docs = {}
for d in manifest["documents"]:
    t = (ROOT / "data/docs" / f"{d['doc_id']}.txt").read_text(encoding="utf8")
    if hashlib.sha256(t.encode("utf8")).hexdigest() != d["sha256"]:
        err(f"{d['doc_id']}: file hash differs from manifest")
    docs[d["doc_id"]] = (t, sections(t))
coll = hashlib.sha256("".join(d["sha256"] for d in manifest["documents"]).encode()).hexdigest()
if coll != manifest["collection_sha256"]:
    err("collection hash mismatch")

all_questions = {}
for name, expect_n in (("eval", 8), ("dev", 8)):
    qs, ans = load(f"eval/{name}_questions.json"), load(f"eval/{name}_expected_answers.json")
    for f in (qs, ans):
        if f["collection_sha256"] != coll:
            err(f"{name}: collection hash differs from manifest")
    if len(qs["questions"]) != expect_n:
        err(f"{name}: expected {expect_n} questions, got {len(qs['questions'])}")
    counts = {}
    for q in qs["questions"]:
        counts[q["category"]] = counts.get(q["category"], 0) + 1
        if set(q) != {"id", "category", "question"}:
            err(f"{q['id']}: question file has unexpected keys {set(q)}")
        all_questions.setdefault(q["question"].strip().lower(), []).append(q["id"])
    if counts != CATS:
        err(f"{name}: category counts {counts}")
    by_id = {a["id"]: a for a in ans["answers"]}
    if set(by_id) != {q["id"] for q in qs["questions"]}:
        err(f"{name}: ids differ between question and answer files")
    for q in qs["questions"]:
        a = by_id[q["id"]]
        if a["category"] != q["category"]:
            err(f"{q['id']}: category differs between files")
        sup = a["supporting"]
        req = [s for s in sup if s["role"] == "required"]
        if q["category"] == "absent" and sup:
            err(f"{q['id']}: absent question must have no supporting passages")
        if q["category"] != "absent" and not req:
            err(f"{q['id']}: needs at least one required passage")
        if q["category"] == "multi_document" and len({s["doc_id"] for s in req}) < 2:
            err(f"{q['id']}: multi_document needs required passages from 2+ documents")
        if q["category"] == "unclear_or_conflicting" and len(req) < 2:
            err(f"{q['id']}: conflicting question needs 2+ required passages")
        if q["category"] == "multi_document":
            # Each required passage must bring a term found in its own document but in none of the
            # other required documents, so no single document can supply the whole answer.
            req_docs = {s["doc_id"] for s in req}
            for s in req:
                terms = s.get("distinguishing_terms", [])
                if not terms:
                    err(f"{q['id']}: required passage in {s['doc_id']} has no distinguishing_terms")
                for term in terms:
                    if term not in docs[s["doc_id"]][0]:
                        err(f"{q['id']}: term '{term}' not in {s['doc_id']}")
                    for other in req_docs - {s["doc_id"]}:
                        if term in docs[other][0]:
                            err(f"{q['id']}: term '{term}' also occurs in {other}, so it does not separate the documents")
        for s in sup:
            if s["doc_id"] not in docs:
                err(f"{q['id']}: unknown doc {s['doc_id']}")
                continue
            _, secs = docs[s["doc_id"]]
            if s["section"] not in secs and s["section"] != "Abstract":
                err(f"{q['id']}: section '{s['section']}' not in {s['doc_id']}")
                continue
            body = secs[""] if s["section"] == "Abstract" else secs[s["section"]]
            n = body.count(s["quote"])
            if n != 1:
                err(f"{q['id']}: quote found {n}x in {s['doc_id']} / {s['section']}: {s['quote'][:50]}")
            ids = s["passage_ids"]  # exact mapping is verified by scripts/map_eval_passages.py --check
            if not ids or not all(re.fullmatch(re.escape(s["doc_id"]) + r"-P[0-9]+", i) for i in ids):
                err(f"{q['id']}: passage_ids must be IDs of the supporting document, got {ids}")
        if any(a["expected_answer"][:60] in t for t, _ in docs.values()):
            err(f"{q['id']}: expected answer text found inside a document")
for qtext, ids in all_questions.items():
    if len(ids) > 1:
        err(f"duplicate question text across sets: {ids}")

if errors:
    print("FAILED")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print(f"OK: collection {coll[:12]}..., 8 eval + 8 dev questions, all quotes verified.")
