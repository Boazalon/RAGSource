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

PROMPT_VERSION = "3"
INSTRUCTIONS = (
    "You extract a knowledge graph from short passages. Each passage starts with its ID in square brackets. "
    "Work on each passage separately and use ONLY that passage's own words: no outside knowledge, no entities "
    "or relations taken from another passage, no pronoun resolution.\n"
    "Reply with one JSON object and nothing else:\n"
    '{"passages": [{"passage_id": "<ID exactly as given>", '
    '"entities": [{"name": "<main name as written in the passage>", "type": "<one of: ' + ", ".join(ENTITY_TYPES) + '>", '
    '"quote": "<exact words copied from the passage that mention it>", '
    '"aliases": ["<other forms of the SAME entity written in this passage, e.g. an abbreviation or a shorter name, '
    'copied exactly; empty list if none>"]}], '
    '"relations": [{"source": "<entity name or alias>", "relation": "<finite verb phrase, at most '
    f'{MAX_RELATION_WORDS} words>", "target": "<entity name or alias>", '
    '"quote": "<one exact contiguous span copied from the passage that states the relation and contains a form '
    '(name or alias) of both entities>"}]}]}\n'
    "Give exactly one object per passage, in the order given, with the passage ID copied exactly. "
    "Every relation source and target must be an entity name or alias of that passage. "
    "The relation label must start with a verb, for example 'binds to', 'is composed of', 'inhibits'; do not use "
    "noun phrases such as 'interference with' or 'dependence on'. "
    "If the passage says that something is restrained, prevented, inhibited, blocked, absent or does not happen, "
    "the label must say so (for example 'is restrained from activating'); never state the opposite of the passage. "
    "If the passage limits or qualifies a relation (only, may, can, in one organism or phase), keep that "
    "qualifier in the label or leave the relation out. The source must be the one that performs the verb: "
    "for 'X requires Y' the source is X, the one that requires. "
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


def _form_in(form, text):
    """True if ``form`` occurs in ``text`` as a whole token sequence (case-insensitive, no partial words)."""
    pattern = r"(?<!\w)" + re.escape(_norm(form)) + r"(?!\w)"
    return re.search(pattern, _norm(text), re.IGNORECASE) is not None


def _name_key(name):
    return re.sub(r"[\s\-_]+", "", name).casefold()


# A quote that says something is restrained, prevented, absent or inhibited must be reflected in the label.
NEGATION_CUES = re.compile(
    r"(?<!\w)(?:not|no|never|cannot|unable|without|fail\w*|prevent\w*|restrain\w*|block\w*|inhibit\w*|"
    r"suppress\w*|repress\w*)(?!\w)", re.IGNORECASE)


HEDGE_CUES = re.compile(
    r"(?<!\w)(?:may|might|can|could|only|possibly|likely|probably|perhaps|often|sometimes|unless|although|"
    r"suggest\w*|appear\w*)(?!\w)", re.IGNORECASE)
BE_VERBS = {"is", "are", "was", "were", "be", "been", "being"}
AUXILIARIES = {"can", "may", "might", "could", "would", "should", "will", "must", "does", "do", "did", "also", "not",
               "cannot"}


def _spans(forms, text):
    """Start and end offsets of every whole-token occurrence of any form in ``text``."""
    found = []
    for form in forms:
        pattern = r"(?<!\w)" + re.escape(_norm(form)) + r"(?!\w)"
        found.extend((m.start(), m.end()) for m in re.finditer(pattern, text, re.IGNORECASE))
    return found


def contradicts_direction(label, quote, source_forms, target_forms):
    """Conservative direction check: True only when the evidence clearly shows the ends are swapped.

    It applies only to an active label (no form of "to be") whose first word occurs unchanged in the
    quote, not preceded by a form of "to be" there, and only when the source occurs solely after that
    verb and the target solely before it. Passive labels, other verb forms and every unclear case
    are left alone (this is a safeguard, not a parser).
    """
    words = label.lower().split()
    if not words or words[0] in AUXILIARIES or any(w in BE_VERBS for w in words):
        return False
    text = _norm(quote)
    tokens = [(m.group().lower(), m.start()) for m in re.finditer(r"\w+", text)]
    hits = [k for k, (word, _) in enumerate(tokens) if word == words[0]]
    if not hits:
        return False
    k = hits[0]
    if any(tokens[j][0] in BE_VERBS for j in (k - 1, k - 2) if j >= 0):
        return False
    verb_at = tokens[k][1]
    sources, targets = _spans(source_forms, text), _spans(target_forms, text)
    return bool(sources and targets and all(a >= verb_at for a, _ in sources)
                and all(b <= verb_at for _, b in targets))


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

    ``passage_texts`` maps the IDs that were sent to their stored text. Rules: a quote must occur
    verbatim (whitespace collapsed, case-sensitive) in that passage; an entity name must occur in
    its own quote as whole tokens; an alias must occur in the passage as whole tokens and belong to
    exactly one entity of that passage; a relation endpoint must be the name or a validated alias of
    an accepted entity, and the relation quote must contain a form (name or alias) of both ends;
    if the quote carries a negation or restraint cue the label must carry one too.
    Unknown passage IDs and unsupported items are rejected with a reason.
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
        forms = {}  # name/alias key -> index of the accepted entity that owns it
        pending = []  # (entity index, raw aliases) claimed after all names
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
            elif not _form_in(name, quote):
                reject(pid, "entity", entity, "name does not occur in its quote")
            elif _name_key(name) in forms:
                reject(pid, "entity", entity, "duplicate entity in this passage")
            else:
                forms[_name_key(name)] = len(graph.entities)
                graph.entities.append({"name": name, "type": kind, "quote": quote, "aliases": []})
                pending.append((len(graph.entities) - 1, entity.get("aliases")))
        # Names take priority over aliases: aliases are claimed only after every name is registered.
        for owner, raw in pending:
            for alias in raw if isinstance(raw, list) else []:
                name = graph.entities[owner]["name"]
                if not _text(alias) or not _form_in(alias, text):
                    reject(pid, "alias", {"entity": name, "alias": alias}, "alias does not occur in the passage")
                elif _name_key(alias) in forms and forms[_name_key(alias)] != owner:
                    reject(pid, "alias", {"entity": name, "alias": alias}, "alias already belongs to another entity")
                elif _name_key(alias) not in forms:
                    forms[_name_key(alias)] = owner
                    graph.entities[owner]["aliases"].append(alias)
        for relation in block.get("relations") or []:
            report.proposed_relations += 1
            src, rel, dst, quote = (_text(relation.get(k)) if isinstance(relation, dict) else None
                                    for k in ("source", "relation", "target", "quote"))
            if not (src and rel and dst and quote):
                reject(pid, "relation", relation, "missing source, relation, target or quote")
                continue
            ends = [forms.get(_name_key(src)), forms.get(_name_key(dst))]
            if len(rel.split()) > MAX_RELATION_WORDS:
                reason = f"relation longer than {MAX_RELATION_WORDS} words"
            elif _norm(quote) not in _norm(text):
                reason = "quote is not verbatim in the passage"
            elif None in ends:
                reason = "source or target is not a name or validated alias of an accepted entity"
            elif not all(any(_form_in(f, quote) for f in [graph.entities[i]["name"], *graph.entities[i]["aliases"]])
                         for i in ends):
                reason = "quote must contain a name or validated alias of both source and target"
            elif NEGATION_CUES.search(quote) and not NEGATION_CUES.search(rel):
                reason = "quote contains a negation or restraint cue that the relation label does not state"
            elif contradicts_direction(rel, quote, *([graph.entities[i]["name"], *graph.entities[i]["aliases"]]
                                                     for i in ends)):
                reason = "relation direction contradicts the quote (active verb, ends swapped)"
            else:
                graph.relations.append({
                    "source": graph.entities[ends[0]]["name"], "relation": rel.strip(),
                    "target": graph.entities[ends[1]]["name"], "quote": quote,
                    "hedged": bool(HEDGE_CUES.search(quote) and not HEDGE_CUES.search(rel))})
                continue
            reject(pid, "relation", relation, reason)
    report.missing_passages = [pid for pid in passage_texts if pid not in accepted]
    return report
