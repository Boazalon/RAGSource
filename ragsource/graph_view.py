"""Text views of the saved graph and of stored passages, for the CLI inspection commands (M4b)."""
import re


def _matches(node, wanted):
    wanted = wanted.casefold().strip()
    return any(f.casefold() == wanted for f in [node["name"], *node["aliases"]]) or wanted == node["id"].casefold()


def inspect_entity(graph, passages, name, max_edges=12):
    """Lines describing the node(s) called ``name``: aliases, edges with quotes, and the supporting passages."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    found = [n for n in graph["nodes"] if _matches(n, name)]
    if not found:
        return [f"No entity named {name!r} in the graph (names and aliases are matched exactly, ignoring case)."]
    lines = []
    for node in found:
        edges = [e for e in graph["edges"] if node["id"] in (e["source"], e["target"])]
        lines.append(f"{node['id']}  {node['name']}  ({node['type']})  aliases: {', '.join(node['aliases']) or 'none'}")
        lines.append(f"  mentioned in {len({m['passage_id'] for m in node['mentions']})} passages; {len(edges)} relationships")
        shown = set()
        for edge in edges[:max_edges]:
            note = "  [qualified in the passage]" if edge.get("hedged") else ""
            lines.append(f"  {edge['id']}  {nodes[edge['source']]['name']} -[{edge['relation']}]-> "
                         f"{nodes[edge['target']]['name']}{note}")
            for ev in edge["evidence"]:
                lines.append(f"      [{ev['passage_id']}] \"{ev['quote']}\"")
                shown.add(ev["passage_id"])
        if len(edges) > max_edges:
            lines.append(f"  ... {len(edges) - max_edges} more relationships not shown")
        for pid in sorted(shown):
            lines.append(f"  source passage [{pid}]: {passages[pid]['text']}" if pid in passages else f"  [{pid}] missing")
    return lines


def show_passage(passages, passage_id):
    passage = passages.get(passage_id.strip().upper())
    if not passage:
        return [f"No stored passage {passage_id!r}."]
    return [f"[{passage['id']}] {passage['source_url']}", passage["text"]]
