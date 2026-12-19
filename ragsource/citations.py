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
    """Skeleton only: behaviour is added test-first."""
    return CitationResult(citations=[], unknown_ids=[])
