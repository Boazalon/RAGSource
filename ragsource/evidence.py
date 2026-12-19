"""Build the evidence block sent to the model under a token limit (D-010)."""
from dataclasses import dataclass

EVIDENCE_LIMIT = 2000


@dataclass(frozen=True)
class Evidence:
    text: str  # the exact block placed in the prompt
    items: list  # the items that fit, in rank order (these are the "evidence passages sent")
    skipped_ids: list  # ranked items left out because they did not fit
    tokens: int  # count_tokens(text), exact for the tokenizer used
    limit: int


def format_item(item):
    """One evidence item as shown to the model: its ID label, its stored text, then an optional graph label.

    The label (GraphRAG only) is a hint derived from the graph; the stored text stays the authority.
    """
    label = item.get("label")
    return f"[{item['id']}] {item['text']}" + (f"\n{label}" if label else "")


def build_evidence(ranked_items, count_tokens, limit=EVIDENCE_LIMIT):
    """Add whole items in rank order while the whole block stays within ``limit`` tokens.

    An item that does not fit is skipped and the next one is tried; items are never cut,
    so every quote stays verbatim. The count is taken on the finished block (labels and
    separators included), not as a sum of parts. The question and fixed instructions are
    outside this block and outside the limit.
    """
    chosen, skipped = [], []
    text = ""
    for item in ranked_items:
        candidate = "\n\n".join([*map(format_item, chosen), format_item(item)])
        if count_tokens(candidate) <= limit:
            chosen.append(item)
            text = candidate
        else:
            skipped.append(item["id"])
    return Evidence(text=text, items=chosen, skipped_ids=skipped,
                    tokens=count_tokens(text) if text else 0, limit=limit)
