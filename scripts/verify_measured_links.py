"""Read every measured trace and its dataset link back from Langfuse and compare with the saved records (D-016).

Run: uv run python -m scripts.verify_measured_links eval/runs/measured_<run>.jsonl
"""
import json
import sys
import time
from pathlib import Path

from scripts import verify_trace
from scripts.live_smoke import load_env_file

ROOT = Path(__file__).resolve().parent.parent


def main(path):
    load_env_file(ROOT / ".env")
    from langfuse import get_client

    client = get_client()
    records = [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines()]
    report = json.loads(Path(path).with_suffix(".json").read_text(encoding="utf8"))
    dataset_id = client.get_dataset(report["dataset"]).id
    items = {method: verify_trace.fetch_linkage(client, run_name) for method, run_name in report["run_names"].items()}
    results = []
    for r in records:
        run_name = report["run_names"][r["method"]]
        checks = verify_trace.check_linkage(items[r["method"]], r, dataset_id, run_name)
        rows, _ = verify_trace.fetch(client, r["trace_id"], attempts=2)
        checks += verify_trace.check(r, rows)[:3]  # three observations, root, parent links
        results.append({"question": r["question_id"], "method": r["method"], "trace_id": r["trace_id"],
                        "passed": all(ok for _, ok, _ in checks), "failed": [n for n, ok, _ in checks if not ok]})
        print(("PASS " if results[-1]["passed"] else "FAIL ") + f"{r['question_id']}/{r['method']} {r['trace_id']}")
    out = ROOT / "docs" / "evidence" / f"measured_links_check_{records[0]['run_id']}.json"
    out.write_text(json.dumps({"label": "live", "date": time.strftime("%Y-%m-%d"), "dataset": report["dataset"],
                               "items_per_run": {m: len(v) for m, v in items.items()}, "results": results},
                              indent=1) + "\n", encoding="utf8")
    print(f"items per run: { {m: len(v) for m, v in items.items()} }; saved {out.relative_to(ROOT)}")
    return 0 if all(x["passed"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
