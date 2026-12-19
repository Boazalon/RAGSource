"""Offline check of graph retrieval on the DEVELOPMENT questions (no API call, no evaluation question).

For each development question: linked entities, how many passages the relations moved up, how the
2,000-token evidence block differs from ordinary RAG, and whether the expected supporting passages
(development answers only) are in the block.
Run: HF_HUB_OFFLINE=1 uv run python -m scripts.check_graph_retrieval
"""
import json
import sys

from ragsource.collection import load_collection
from ragsource.embeddings import MiniLMEmbedder
from ragsource.evidence import build_evidence
from ragsource.graph import load_graph
from ragsource.graph_retrieve import GraphRetriever
from ragsource.index import load_index
from ragsource.retrieve import make_retriever
from ragsource.tokens import load_gemma_counter
from scripts.build_graph import ROOT


def main(options):
    _, sha = load_collection(ROOT)
    index = load_index(ROOT / "index", {"collection_sha256": sha})
    embedder, count = MiniLMEmbedder(), load_gemma_counter()
    graph = load_graph(ROOT / "index/graph.json", {"collection_sha256": sha})
    graph_retrieve, plain_retrieve = GraphRetriever(index, graph, embedder, k=30, **options), make_retriever(index, embedder, 30)
    questions = json.loads((ROOT / "eval/dev_questions.json").read_text())["questions"]
    expected = {a["id"]: {i for s in a["supporting"] for i in s["passage_ids"]}
                for a in json.loads((ROOT / "eval/dev_expected_answers.json").read_text())["answers"]}
    print(f"options={options}")
    for q in questions:
        assert q["id"].startswith("DQ")
        plain = build_evidence(plain_retrieve(q["question"]), count)
        graphed = build_evidence(graph_retrieve(q["question"]), count)
        trace = graph_retrieve.last_trace
        need = expected[q["id"]]
        in_plain = {i["id"] for i in plain.items}
        in_graph = {i["id"] for i in graphed.items}
        relations = sum(len(i.get("relations", [])) for i in graphed.items)
        print(f"{q['id']} [{q['category']}] seeds={[(s['name'], s['how']) for s in trace['seeds']]}")
        print(f"   passages plain={len(plain.items)} ({plain.tokens} tok) graph={len(graphed.items)} ({graphed.tokens} tok); "
              f"only-in-graph={sorted(in_graph - in_plain)} only-in-plain={len(in_plain - in_graph)}; relations shown={relations}; "
              f"expected {sorted(need)} plain={need <= in_plain} graph={need <= in_graph}")
    return 0


if __name__ == "__main__":
    sys.exit(main(json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}))
