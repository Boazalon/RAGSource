"""GraphRAG retrieval skeleton (D-014): returns the plain vector ranking only. Behaviour comes in the next commit."""


class GraphRetriever:
    def __init__(self, index, graph, embed, k=30, **options):
        self.index, self.embed, self.k = index, embed, k
        self.last_trace = {}

    def __call__(self, question):
        query = self.embed([question])[0]
        return [dict(p) for p, _ in self.index.search(query, self.k)]
