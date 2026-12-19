"""Resolve model-generated passage IDs into verified citations (M3e)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Citation:
    passage_id: str
    text: str
    source_url: str


@dataclass(frozen=True)
class CitationResult:
    citations: list
    unknown_ids: list


def resolve_citations(cited_ids, evidence_passages):
    """Turn cited IDs into citations using only the evidence passages."""
    by_id = {p["id"]: p for p in evidence_passages}
    citations = []
    unknown_ids = []
    seen = set()
    for passage_id in cited_ids:
        if passage_id in seen:
            continue
        seen.add(passage_id)
        if passage_id not in by_id:
            unknown_ids.append(passage_id)
            continue
        passage = by_id[passage_id]
        citations.append(Citation(passage_id, passage["text"], passage["source_url"]))
    return CitationResult(citations=citations, unknown_ids=unknown_ids)
