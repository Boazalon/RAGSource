"""Ordinary-RAG retrieval: embed the question, return the top passages ranked (D-009)."""


def make_retriever(index, embed, k=30):
    """Return ``retrieve(question) -> list of passage dicts`` ordered best first."""

    def retrieve(question):
        query = embed([question])[0]
        return [passage for passage, _score in index.search(query, k)]

    return retrieve
