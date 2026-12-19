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


def _unique_in_order(items):
    """Drop repeats, keeping the position of the first mention."""
    return list(dict.fromkeys(items))


def resolve_citations(cited_ids, evidence_passages):
    """Turn cited IDs into citations using only the evidence passages.

    Citation text and URL are copied from the evidence, never from the model.
    IDs missing from the evidence are returned in ``unknown_ids``.
    """
    by_id = {p["id"]: p for p in evidence_passages}
    citations, unknown_ids = [], []
    for passage_id in _unique_in_order(cited_ids):
        passage = by_id.get(passage_id)
        if passage is None:
            unknown_ids.append(passage_id)
        else:
            citations.append(Citation(passage_id, passage["text"], passage["source_url"]))
    return CitationResult(citations=citations, unknown_ids=unknown_ids)
