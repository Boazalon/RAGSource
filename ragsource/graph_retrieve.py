"""GraphRAG retrieval (D-014): link entities in the question, expand along relations, rank passages.

The graph only decides *which stored passages* are shown and in what order; every item that leaves
this module is a stored passage with its original text. The relations that support a passage are
attached as a short label (counted in the evidence budget) and as structured data for inspection.
"""
import math
import re
from collections import Counter

import numpy as np


def _whole_token(form, text):
    return re.search(r"(?<!\w)" + re.escape(form) + r"(?!\w)", text, re.IGNORECASE) is not None


class GraphRetriever:
    """``retriever(question) -> ranked evidence items``; ``last_trace`` explains the last call.

    Ranking: ``score = cosine(question, passage) + relation_weight * graph_support``, where
    ``graph_support`` (0 to 1) is the summed weight of the selected relations a passage supports,
    scaled by the best passage. Seed entities come from whole-token name or alias matches in the
    question (weight 1) and from the nearest entity names by embedding (weight = similarity); each
    seed weight is damped by the node's degree so very common entities such as "cell cycle" do not
    flood the result.
    """

    def __init__(self, index, graph, embed, k=30, relation_weight=0.3, max_edges=12,
                 max_relations_per_passage=3, semantic_k=3, semantic_threshold=0.5, min_form_chars=2):
        self.index, self.embed, self.k = index, embed, k
        self.relation_weight, self.max_edges = relation_weight, max_edges
        self.max_relations_per_passage = max_relations_per_passage
        self.semantic_k, self.semantic_threshold, self.min_form_chars = semantic_k, semantic_threshold, min_form_chars
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.incident = {}
        for edge in graph["edges"]:
            for end in (edge["source"], edge["target"]):
                self.incident.setdefault(end, []).append(edge)
        self.forms = [(n["id"], form) for n in graph["nodes"] for form in [n["name"], *n["aliases"]]]
        self.form_matrix = np.asarray(embed([f for _, f in self.forms]), dtype=np.float32) if self.forms else None
        self.last_trace = {}

    def _damp(self, node_id, base):
        return base / math.log2(2 + len(self.incident.get(node_id, [])))

    def _seeds(self, question, query):
        seeds = {}
        for node_id, form in self.forms:
            if len(form) >= self.min_form_chars and _whole_token(form, question) and node_id not in seeds:
                seeds[node_id] = {"node": node_id, "name": self.nodes[node_id]["name"], "how": "name", "similarity": 1.0}
        if self.form_matrix is not None:
            best = {}
            for (node_id, _), sim in zip(self.forms, self.form_matrix @ query):
                if node_id not in seeds and sim >= self.semantic_threshold:
                    best[node_id] = max(best.get(node_id, -1.0), float(sim))
            for node_id, sim in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))[:self.semantic_k]:
                seeds[node_id] = {"node": node_id, "name": self.nodes[node_id]["name"], "how": "semantic", "similarity": sim}
        for seed in seeds.values():
            seed["weight"] = self._damp(seed["node"], seed["similarity"])
        return sorted(seeds.values(), key=lambda s: (-s["weight"], s["node"]))

    def _relation(self, edge, passage_id, weight):
        quote = next((e["quote"] for e in edge["evidence"] if e["passage_id"] == passage_id), "")
        return {"edge_id": edge["id"], "source": self.nodes[edge["source"]]["name"], "relation": edge["relation"],
                "target": self.nodes[edge["target"]]["name"], "hedged": bool(edge.get("hedged")),
                "passage_id": passage_id, "quote": quote, "weight": round(weight, 4),
                "text": f"{self.nodes[edge['source']]['name']} -[{edge['relation']}]-> {self.nodes[edge['target']]['name']}"}

    def __call__(self, question):
        query = np.asarray(self.embed([question])[0], dtype=np.float32)
        cosine = self.index.matrix @ query
        seeds = self._seeds(question, query)
        weights, edges = Counter(), {}
        for seed in seeds:
            for edge in self.incident.get(seed["node"], []):
                weights[edge["id"]] += seed["weight"]
                edges[edge["id"]] = edge
        selected = sorted(weights, key=lambda e: (-weights[e], e))[:self.max_edges]
        position = {p["id"]: i for i, p in enumerate(self.index.passages)}
        support = Counter()
        for edge_id in selected:
            for passage_id in edges[edge_id]["passage_ids"]:
                if passage_id in position:
                    support[passage_id] += weights[edge_id]
        score = cosine.copy()
        if support:
            top = max(support.values())
            for passage_id, value in support.items():
                score[position[passage_id]] += self.relation_weight * value / top
        order = np.argsort(-score, kind="stable")[:self.k]
        vector_rank = {int(i): r for r, i in enumerate(np.argsort(-cosine, kind="stable"))}
        items, promoted = [], []
        for rank, i in enumerate(order):
            passage = dict(self.index.passages[int(i)])
            mine = sorted((e for e in selected if passage["id"] in edges[e]["passage_ids"]),
                          key=lambda e: (-weights[e], e))[:self.max_relations_per_passage]
            relations = [self._relation(edges[e], passage["id"], weights[e]) for e in mine]
            if relations:
                passage["relations"] = relations
                passage["label"] = "Graph relations from this passage: " + "; ".join(
                    r["text"] + (" (qualified in the passage)" if r["hedged"] else "") for r in relations)
            if rank < vector_rank[int(i)]:
                promoted.append(passage["id"])
            items.append(passage)
        self.last_trace = {"seeds": seeds, "edges": selected, "promoted": promoted,
                           "vector_top": [self.index.passages[int(i)]["id"] for i in np.argsort(-cosine, kind="stable")[:self.k]]}
        return items
