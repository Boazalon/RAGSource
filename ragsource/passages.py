"""Split a document into passages with stable IDs and exact source offsets (D-007)."""
import re
from dataclasses import dataclass

DEFAULT_MAX_TOKENS = 200

# A block is a run of consecutive non-blank lines (blocks are separated by blank lines).
_BLOCK = re.compile(r"(?:[ \t]*\S[^\n]*(?:\n|\Z))+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])")
_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class Passage:
    """``text == source[start:end]`` for the document text it was split from."""

    id: str
    doc_id: str
    section: str
    text: str
    start: int
    end: int


def _spans_between(text, start, end, pattern):
    """Spans of the pieces of ``text[start:end]`` separated by ``pattern`` matches."""
    spans, piece_start = [], start
    for m in pattern.finditer(text, start, end):
        spans.append((piece_start, m.start()))
        piece_start = m.end()
    spans.append((piece_start, end))
    return spans


def _pack(text, spans, count_tokens, max_tokens):
    """Greedily join consecutive spans while the joined slice stays within the limit.

    The count is taken on the real joined slice (not a sum), so it is exact.
    """
    packed = []
    group_start, group_end = spans[0]
    for start, end in spans[1:]:
        if count_tokens(text[group_start:end]) <= max_tokens:
            group_end = end
        else:
            packed.append((group_start, group_end))
            group_start, group_end = start, end
    packed.append((group_start, group_end))
    return packed


def _fit(text, start, end, count_tokens, max_tokens):
    """Spans covering ``text[start:end]`` that each fit the limit.

    Cut at sentence boundaries first, then at words for a sentence that is still too long.
    A single word above the limit is kept whole (it cannot be cut without altering the text).
    """
    if count_tokens(text[start:end]) <= max_tokens:
        return [(start, end)]
    sentences = _spans_between(text, start, end, _SENTENCE_END)
    if len(sentences) > 1:
        fitted = []
        for s, e in sentences:
            fitted.extend(_fit(text, s, e, count_tokens, max_tokens))
        return _pack(text, fitted, count_tokens, max_tokens)
    words = [m.span() for m in _WORD.finditer(text, start, end)]
    return _pack(text, words, count_tokens, max_tokens)


def split_document(text, doc_id, count_tokens, max_tokens=DEFAULT_MAX_TOKENS):
    """Split ``text`` into passages of at most ``max_tokens`` tokens.

    Rules: the first block is the title and is not a passage; a one-line block starting
    with ``#`` is a heading that sets the section of the following passages and is not a
    passage itself; blocks are never merged across sections; no overlap. IDs are
    ``<doc_id>-P<n>`` with ``n`` counted from 1 in document order, so the same text and
    parameters always give the same IDs.
    """
    units = []  # (start, end, section)
    section = ""
    for index, block in enumerate(_BLOCK.finditer(text)):
        start = block.start() + len(block.group()) - len(block.group().lstrip())
        end = block.start() + len(block.group().rstrip())
        if index == 0:
            continue  # title
        first_line = text[start:end]
        if first_line.startswith("#") and "\n" not in first_line:
            section = first_line.lstrip("#").strip()
            continue
        for s, e in _fit(text, start, end, count_tokens, max_tokens):
            units.append((s, e, section))

    passages = []
    group = None  # [start, end, section]
    for start, end, unit_section in units:
        if (
            group is not None
            and group[2] == unit_section
            and count_tokens(text[group[0]:end]) <= max_tokens
        ):
            group[1] = end
            continue
        if group is not None:
            passages.append(group)
        group = [start, end, unit_section]
    if group is not None:
        passages.append(group)

    return [
        Passage(f"{doc_id}-P{n}", doc_id, sec, text[s:e], s, e)
        for n, (s, e, sec) in enumerate(passages, start=1)
    ]
