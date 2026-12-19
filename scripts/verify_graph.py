"""Offline verification of the saved graph: persistence, identity check and provenance (no API call).

Checks: the file loads with the expected identity; every node mention and edge evidence quote occurs
verbatim in the stored passage it names; passage IDs exist; edge endpoints exist; a second merge of the
saved evidence gives byte-identical output; a tampered identity is refused.
Run: uv run python -m scripts.verify_graph
"""
import json
import re
import sys
from pathlib import Path

from ragsource.collection import load_collection
from ragsource.graph import GraphMismatch, load_graph, merge_extractions
from scripts.build_graph import EXCLUSIONS, ROOT, MODEL, SETTINGS, apply_exclusions


def norm(text):
    return re.sub(r"\s+", " ", text).strip()


def main():
    _, collection_sha = load_collection(ROOT)
    passages = {p["id"]: norm(p["text"]) for p in json.loads((ROOT / "index/passages.json").read_text())}
    evidence = json.loads((ROOT / SETTINGS["full"]["evidence"]).read_text())
    expected = {"collection_sha256": collection_sha, "model": MODEL, "prompt_sha256": evidence["meta"]["prompt_sha256"],
                "n_passages_extracted": len(evidence["passages"])}
    graph = load_graph(ROOT / "index/graph.json", expected)
    problems, checked = [], 0
    ids = {n["id"] for n in graph["nodes"]}
    for node in graph["nodes"]:
        for m in node["mentions"]:
            checked += 1
            if m["passage_id"] not in passages or norm(m["quote"]) not in passages[m["passage_id"]]:
                problems.append(("node mention", node["id"], m["passage_id"]))
    for edge in graph["edges"]:
        if edge["source"] not in ids or edge["target"] not in ids or not edge["evidence"]:
            problems.append(("edge endpoints or evidence", edge["id"]))
        for ev in edge["evidence"]:
            checked += 1
            if ev["passage_id"] not in passages or norm(ev["quote"]) not in passages[ev["passage_id"]]:
                problems.append(("edge quote", edge["id"], ev["passage_id"]))
        if edge["passage_ids"] != sorted({e["passage_id"] for e in edge["evidence"]}):
            problems.append(("edge passage_ids", edge["id"]))
    exclusions = json.loads(EXCLUSIONS.read_text())["excluded"]
    again, unmatched = apply_exclusions(evidence["passages"], exclusions)
    same = merge_extractions(again)
    deterministic = (same["nodes"] == graph["nodes"] and same["edges"] == graph["edges"])
    try:
        load_graph(ROOT / "index/graph.json", {**expected, "collection_sha256": "tampered"})
        tamper_refused = False
    except GraphMismatch:
        tamper_refused = True
    excluded_present = [e for e in graph["edges"] for x in exclusions
                        if x["passage_id"] in e["passage_ids"] and any(
                            ev["quote"] == x["quote"] for ev in e["evidence"]) and e["relation"].casefold() == x["relation"].casefold()]
    result = {"nodes": len(graph["nodes"]), "edges": len(graph["edges"]), "quotes_checked": checked,
              "problems": problems, "remerge_identical": deterministic, "tampered_identity_refused": tamper_refused,
              "unmatched_exclusions": unmatched, "excluded_edges_still_present": len(excluded_present),
              "passages_with_any_entity": sum(1 for g in evidence["passages"].values() if g["entities"]),
              "edges_per_passage_covered": len({p for e in graph["edges"] for p in e["passage_ids"]})}
    print(json.dumps(result, indent=1))
    return 1 if problems or not deterministic or not tamper_refused or unmatched or excluded_present else 0


if __name__ == "__main__":
    sys.exit(main())
