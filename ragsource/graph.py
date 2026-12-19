"""Persistent entity-relation graph built from validated per-passage extractions (D-014).

Nodes and edges keep the IDs of the passages (and the verbatim quotes) that support them,
so every relation can be traced back to stored text.
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

SCHEMA_VERSION = 1
IDENTITY_KEYS = ("schema_version", "collection_sha256", "model", "prompt_sha256", "n_passages_extracted")


class GraphMismatch(Exception):
    """The saved graph does not belong to the current collection, model or prompt."""


def plan_batches(passages, size=3):
    """Consecutive passages of the same document, at most ``size`` per batch, in document order."""
    batches, current = [], []
    for passage in passages:
        if current and (len(current) == size or current[-1]["doc_id"] != passage["doc_id"]):
            batches.append(current)
            current = []
        current.append(passage)
    if current:
        batches.append(current)
    return batches


def _key(name):
    return re.sub(r"[\s\-_]+", "", name).casefold()


def _compatible(a, b):
    return a == b or "other" in (a, b)


def merge_extractions(extractions):
    """Merge per-passage results into nodes and edges.

    ``extractions``: ``{passage_id: {"entities": [...], "relations": [...]}}`` with the entity
    shape produced by ``validate_extraction`` (name, type, quote, aliases). Two entity mentions
    become one node only if they share a normalised name or validated alias and their types are
    compatible (equal, or one of them is ``other``). Deterministic for the same input.
    """
    records = []  # one per entity mention: pid, entity dict
    for pid in sorted(extractions):
        for entity in extractions[pid]["entities"]:
            records.append((pid, entity))
    parent = list(range(len(records)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    doc_of = [pid.split("-")[0] for pid, _ in records]
    by_key, candidates = {}, []
    for i, (_, entity) in enumerate(records):
        forms = [(entity["name"], True), *((alias, False) for alias in entity.get("aliases", []))]
        for form, is_name in forms:
            key = _key(form)
            for j, other_is_name in by_key.setdefault(key, []):
                if not _compatible(entity["type"], records[j][1]["type"]):
                    continue
                if (is_name and other_is_name) or doc_of[i] == doc_of[j]:
                    parent[find(i)] = find(j)  # same name anywhere, or any validated alias inside one document
                else:
                    candidates.append((key, i, j))  # an alias link across documents is ambiguous: not merged
            by_key[key].append((i, is_name))
    skipped = {}
    for key, i, j in candidates:
        if find(i) != find(j):
            entry = skipped.setdefault(key, {"key": key, "mentions": set()})
            entry["mentions"].update({(records[i][0], records[i][1]["name"]), (records[j][0], records[j][1]["name"])})
    skipped_alias_merges = [{"key": e["key"], "mentions": [{"passage_id": p, "name": n} for p, n in sorted(e["mentions"])]}
                            for e in sorted(skipped.values(), key=lambda e: e["key"])]
    groups = {}
    for i in range(len(records)):
        groups.setdefault(find(i), []).append(i)

    nodes, node_of = [], {}
    for members in sorted(groups.values(), key=lambda m: min(records[i][1]["name"].casefold() for i in m)):
        names = Counter(records[i][1]["name"] for i in members)
        name = sorted(names, key=lambda n: (-names[n], -len(n), n))[0]
        types = Counter(records[i][1]["type"] for i in members if records[i][1]["type"] != "other")
        kind = types.most_common(1)[0][0] if types else "other"
        forms = {records[i][1]["name"] for i in members}
        for i in members:
            forms.update(records[i][1].get("aliases", []))
        node = {"id": f"N{len(nodes) + 1:04d}", "name": name, "type": kind,
                "aliases": sorted(forms - {name}, key=lambda f: (f.casefold(), f)),
                "mentions": sorted({(records[i][0], records[i][1]["quote"]) for i in members})}
        node["mentions"] = [{"passage_id": p, "quote": q} for p, q in node["mentions"]]
        nodes.append(node)
        for i in members:
            node_of[(records[i][0], _key(records[i][1]["name"]))] = node["id"]

    edges, dropped_self_loops = {}, 0
    for pid in sorted(extractions):
        for relation in extractions[pid]["relations"]:
            src, dst = (node_of.get((pid, _key(relation[end]))) for end in ("source", "target"))
            if src is None or dst is None:
                continue
            if src == dst:
                dropped_self_loops += 1
                continue
            edge = edges.setdefault((src, relation["relation"].casefold(), dst), {
                "source": src, "relation": relation["relation"], "target": dst, "evidence": [], "hedged": False})
            edge["evidence"].append({"passage_id": pid, "quote": relation["quote"]})
            edge["hedged"] = edge["hedged"] or bool(relation.get("hedged"))
    edge_list = sorted(edges.values(), key=lambda e: (e["source"], e["relation"].casefold(), e["target"]))
    for number, edge in enumerate(edge_list, 1):
        edge["id"] = f"E{number:04d}"
        edge["passage_ids"] = sorted({e["passage_id"] for e in edge["evidence"]})
    return {"nodes": nodes, "edges": edge_list, "dropped_self_loops": dropped_self_loops,
            "skipped_alias_merges": skipped_alias_merges}


def apply_exclusions(extractions, exclusions):
    """Drop reviewed relations from ``extractions`` without touching the saved evidence.

    ``exclusions``: dicts with passage_id, source, relation, target (and a reason). Matching ignores
    case and spacing. Returns ``(filtered extractions, unmatched exclusions)``; an unmatched entry
    means the review no longer fits the evidence and must be looked at.
    """
    wanted = {(e["passage_id"], _key(e["source"]), e["relation"].casefold(), _key(e["target"])): e for e in exclusions}
    used, filtered = set(), {}
    for pid, graph in extractions.items():
        kept = []
        for relation in graph["relations"]:
            key = (pid, _key(relation["source"]), relation["relation"].casefold(), _key(relation["target"]))
            if key in wanted:
                used.add(key)
            else:
                kept.append(relation)
        filtered[pid] = {**graph, "relations": kept}
    return filtered, [e for k, e in wanted.items() if k not in used]


def prompt_sha256(instructions):
    return hashlib.sha256(instructions.encode("utf8")).hexdigest()


def save_graph(path, graph, meta):
    document = {"meta": {**meta, "schema_version": SCHEMA_VERSION, "n_nodes": len(graph["nodes"]),
                         "n_edges": len(graph["edges"])}, **graph}
    Path(path).write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf8")


def load_graph(path, expected):
    """Load a saved graph; refuse it if any identity key differs from ``expected``."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError) as error:
        raise GraphMismatch(f"cannot read graph file: {error}") from error
    meta = document.get("meta", {})
    for key in IDENTITY_KEYS:
        if key in expected and meta.get(key) != expected[key]:
            raise GraphMismatch(f"saved graph has {key}={meta.get(key)!r}, expected {expected[key]!r}")
    return document
