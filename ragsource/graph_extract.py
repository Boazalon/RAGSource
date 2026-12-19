"""Graph extraction from passages: prompt and strict validation of the model output (D-014).

The model proposes entities and relations per passage with a verbatim supporting quote.
Nothing it says is trusted: every item is checked against the stored passage text and
rejected, with a reason, if it is not supported.
"""
import json
import re
from dataclasses import dataclass, field

ENTITY_TYPES = ("protein", "gene", "complex", "process", "phase", "structure", "disease", "virus", "other")
MAX_RELATION_WORDS = 6

INSTRUCTIONS = (
    "You extract a knowledge graph from short passages. Each passage starts with its ID in square brackets. "
    "Work on each passage separately and use ONLY that passage's own words: no outside knowledge, no entities "
    "or relations taken from another passage, no pronoun resolution.\n"
    "Reply with one JSON object and nothing else:\n"
    '{"passages": [{"passage_id": "<ID exactly as given>", '
    '"entities": [{"name": "<name as written in the passage>", "type": "<one of: ' + ", ".join(ENTITY_TYPES) + '>", '
    '"quote": "<exact words copied from the passage that mention it>"}], '
    '"relations": [{"source": "<entity name>", "relation": "<short lowercase verb phrase, at most '
    f'{MAX_RELATION_WORDS} words>", "target": "<entity name>", '
    '"quote": "<one exact contiguous span copied from the passage that states the relation and contains both names>"}]}]}\n'
    "Give exactly one object per passage, in the order given, with the passage ID copied exactly. "
    "Every relation source and target must also appear in that passage's entities. "
    "A quote must be copied character for character; if you cannot quote support, leave the item out. "
    "A passage with nothing to extract gets empty lists."
)


class ExtractionFormatError(Exception):
    """The model output is not the required JSON structure at the top level."""


@dataclass
class PassageGraph:
    passage_id: str
    entities: list = field(default_factory=list)
    relations: list = field(default_factory=list)


@dataclass
class ExtractionReport:
    accepted: dict  # passage_id -> PassageGraph (only supported items)
    rejected: list  # dicts: passage_id, kind (entity|relation|passage), item, reason
    missing_passages: list  # IDs that were sent but got no object back
    proposed_entities: int = 0
    proposed_relations: int = 0


def build_messages(passages):
    """``passages``: list of dicts with ``id`` and ``text``."""
    body = "\n\n".join(f"[{p['id']}]\n{p['text']}" for p in passages)
    return [{"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": f"Passages:\n\n{body}"}]


def _norm(text):
    return re.sub(r"\s+", " ", text).strip()


def _in(needle, haystack):
    return _norm(needle).casefold() in _norm(haystack).casefold()


def _name_key(name):
    return re.sub(r"[\s\-_]+", "", name).casefold()


def parse_json(text):
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(body)
    except ValueError as error:
        raise ExtractionFormatError(f"not valid JSON: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("passages"), list):
        raise ExtractionFormatError('top level must be {"passages": [...]}')
    return data


def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def validate_extraction(data, passage_texts):
    """Check every proposed item against the passage it claims to come from.

    ``passage_texts`` maps the IDs that were sent to their stored text. A quote must occur
    verbatim (whitespace collapsed, case-sensitive) in that passage; an entity name must occur
    in its own quote; a relation's source and target must occur in its quote and be accepted
    entities of the same passage. Unknown passage IDs and unsupported items are rejected.
    """
    accepted, rejected = {}, []
    report = ExtractionReport(accepted=accepted, rejected=rejected, missing_passages=[])

    def reject(pid, kind, item, reason):
        rejected.append({"passage_id": pid, "kind": kind, "item": item, "reason": reason})

    for block in data["passages"]:
        pid = block.get("passage_id") if isinstance(block, dict) else None
        if pid not in passage_texts:
            reject(pid, "passage", block, "passage_id was not among the passages sent")
            continue
        if pid in accepted:
            reject(pid, "passage", block, "duplicate object for this passage_id")
            continue
        text = passage_texts[pid]
        graph = accepted[pid] = PassageGraph(pid)
        names = {}
        for entity in block.get("entities") or []:
            report.proposed_entities += 1
            name, kind, quote = (_text(entity.get(k)) if isinstance(entity, dict) else None
                                 for k in ("name", "type", "quote"))
            if not (name and kind and quote):
                reject(pid, "entity", entity, "missing name, type or quote")
            elif kind not in ENTITY_TYPES:
                reject(pid, "entity", entity, f"type not in {ENTITY_TYPES}")
            elif _norm(quote) not in _norm(text):
                reject(pid, "entity", entity, "quote is not verbatim in the passage")
            elif not _in(name, quote):
                reject(pid, "entity", entity, "name does not occur in its quote")
            elif _name_key(name) in names:
                reject(pid, "entity", entity, "duplicate entity in this passage")
            else:
                names[_name_key(name)] = name
                graph.entities.append({"name": name, "type": kind, "quote": quote})
        for relation in block.get("relations") or []:
            report.proposed_relations += 1
            src, rel, dst, quote = (_text(relation.get(k)) if isinstance(relation, dict) else None
                                    for k in ("source", "relation", "target", "quote"))
            if not (src and rel and dst and quote):
                reject(pid, "relation", relation, "missing source, relation, target or quote")
            elif len(rel.split()) > MAX_RELATION_WORDS:
                reject(pid, "relation", relation, f"relation longer than {MAX_RELATION_WORDS} words")
            elif _norm(quote) not in _norm(text):
                reject(pid, "relation", relation, "quote is not verbatim in the passage")
            elif not (_in(src, quote) and _in(dst, quote)):
                reject(pid, "relation", relation, "source and target must both occur in the quote")
            elif _name_key(src) not in names or _name_key(dst) not in names:
                reject(pid, "relation", relation, "source or target is not an accepted entity of this passage")
            else:
                graph.relations.append({"source": names[_name_key(src)], "relation": rel.strip(),
                                        "target": names[_name_key(dst)], "quote": quote})
    report.missing_passages = [pid for pid in passage_texts if pid not in accepted]
    return report
