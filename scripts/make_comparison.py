"""Build the comparison table for manual scoring from the saved measured records (D-016, requirements M5c-M5f).

Reads eval/runs/measured_<run>.jsonl (+ its .json report for trace links) and the reference answers, and writes
eval/runs/comparison_<run>.md and .csv. The two judgment columns are left empty on purpose: the student fills
them in. Nothing here judges an answer; "code check" only says whether every cited ID was among the passages sent.
Run: uv run python -m scripts.make_comparison eval/runs/measured_<run>.jsonl
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANSWER = ("correct", "partly_correct", "incorrect")
SUPPORT = ("supported", "partly_supported", "unsupported", "not_applicable")
METHOD = {"rag": "ordinary RAG", "graph": "GraphRAG"}


def number(value, digits=2, empty="unavailable"):
    return empty if value is None else f"{value:.{digits}f}"


def rows_for(records, urls):
    return [{"question": r["question_id"], "category": r["category"], "method": METHOD[r["method"]], "outcome": r["outcome"],
             "model_status": r["status"] or "-", "code_check": "citations resolved" if r["verified"] else "UNVERIFIED",
             "cited_ids": " ".join(c["passage_id"] for c in r["citations"]) or "-",
             "evidence_tokens": r["evidence_tokens"] if r["evidence_tokens"] is not None else "unavailable",
             "prompt_tokens": r["prompt_tokens"] if r["prompt_tokens"] is not None else "unavailable",
             "completion_tokens": r["completion_tokens"] if r["completion_tokens"] is not None else "unavailable",
             "http_requests": r["http_requests"], "seconds": number(r["elapsed_seconds"]),
             "cost_usd": number(r["estimated_cost_usd"], 6), "trace": urls.get(f"{r['question_id']}/{r['method']}", ""),
             "answer_correctness": "", "citation_support": "", "notes": ""} for r in records]


def markdown(records, rows, answers, report):
    total = {"requests": sum(r["http_requests"] for r in records), "prompt": sum(r["prompt_tokens"] or 0 for r in records),
             "completion": sum(r["completion_tokens"] or 0 for r in records),
             "cost": sum(r["estimated_cost_usd"] or 0 for r in records), "seconds": sum(r["elapsed_seconds"] or 0 for r in records),
             "unavailable": sum(r["estimated_cost_usd"] is None for r in records)}
    out = [f"# Comparison for manual scoring: run `{records[0]['run_id']}` ({report.get('date', '')})", "",
           f"Protocol `{records[0]['protocol_id']}`, model `google/gemma-4-31b-it`, evidence limit 2,000 Gemma tokens, "
           f"{len(records)} runs ({sum(r['outcome'] != 'answered' for r in records)} failed or stopped). "
           f"Dataset `{report.get('dataset', '')}` in Langfuse; every row links to its trace. Results are as produced: nothing was rerun.", "",
           "**To fill in (the student judges, reading the cited passages below):** "
           f"`answer_correctness` = {' / '.join(ANSWER)}; `citation_support` = {' / '.join(SUPPORT)} (judged separately). "
           "`code check` is not a judgment: it only means every cited ID was among the passages sent to the model.", "",
           "| Question | Category | Method | Outcome | Model status | Code check | Cited IDs | Evid. tok | Prompt / compl. tok | Req. | Seconds | Est. cost USD | answer_correctness | citation_support |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in rows:
        out.append(f"| {x['question']} | {x['category']} | {x['method']} | {x['outcome']} | {x['model_status']} | {x['code_check']} | "
                   f"{x['cited_ids']} | {x['evidence_tokens']} | {x['prompt_tokens']} / {x['completion_tokens']} | {x['http_requests']} | "
                   f"{x['seconds']} | {x['cost_usd']} |  |  |")
    out += ["", f"**Totals (query time only):** {len(records)} runs, {total['requests']} model requests, {total['prompt']:,} prompt and "
            f"{total['completion']:,} completion tokens, estimated cost ${total['cost']:.4f} (usage x listed price; "
            f"{total['unavailable']} runs without usage), {total['seconds']:.1f} s of query time in total. "
            "Indexing is recorded separately and is not in these totals: vector index build 4.7 s; graph build 249 s, 48 requests, "
            "$0.0245 on the key counter ($0.034 estimated).", "", "---", "", "## Answers, citations and reference answers", ""]
    by_q = {}
    for r in records:
        by_q.setdefault(r["question_id"], []).append(r)
    for qid, runs in by_q.items():
        ref = answers[qid]
        out += [f"### {qid} ({runs[0]['category']})", "", f"**Question:** {runs[0]['question']}", "",
                f"**Reference answer:** {ref['expected_answer']}", "",
                "**Reference passages:** " + (", ".join(sorted({i for s in ref['supporting'] for i in s['passage_ids']})) or "none (absent question)"), ""]
        for r in runs:
            out += [f"#### {METHOD[r['method']]} — {r['outcome']}, model status `{r['status'] or '-'}`, {number(r['elapsed_seconds'])} s", "",
                    f"Trace: {report.get('trace_urls', {}).get(qid + '/' + r['method'], 'n/a')}", ""]
            if r["outcome"] != "answered":
                out += [f"No answer. Error: {r['error']}", ""]
                continue
            out += [f"**Answer:** {r['answer']}", ""]
            if r["unknown_ids"]:
                out += [f"**Rejected IDs:** {', '.join(r['unknown_ids'])}", ""]
            for c in r["citations"]:
                out += [f"- `{c['passage_id']}` ({c['source_url']}): \"{c['text'].strip()}\""]
            if not r["citations"]:
                out += ["- (no citations)"]
            if r["relations_shown"]:
                out += ["", "Graph relationships shown to the model: " + "; ".join(f"{x['text']} [{x['passage_id']}]" for x in r["relations_shown"])]
            out += ["", "judgment: answer_correctness = ____ ; citation_support = ____ ; notes: ____", ""]
    return "\n".join(out) + "\n"


def main(path):
    path = Path(path)
    records = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    report = json.loads(path.with_suffix(".json").read_text(encoding="utf8")) if path.with_suffix(".json").exists() else {}
    answers = {a["id"]: a for a in json.loads((ROOT / "eval" / "eval_expected_answers.json").read_text(encoding="utf8"))["answers"]}
    rows = rows_for(records, report.get("trace_urls", {}))
    run_id = records[0]["run_id"]
    (path.parent / f"comparison_{run_id}.md").write_text(markdown(records, rows, answers, report), encoding="utf8")
    with (path.parent / f"comparison_{run_id}.csv").open("w", newline="", encoding="utf8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote comparison_{run_id}.md and .csv ({len(rows)} rows)")


if __name__ == "__main__":
    main(sys.argv[1])
