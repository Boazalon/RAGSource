"""Interactive command-line interface: choose a method, ask questions, exit (requirement: repeated use)."""
import argparse
import logging
import os
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from ragsource.llm import LLMError, RequestCap

log = logging.getLogger("ragsource.cli")
ROOT = Path(__file__).resolve().parent.parent
TEST_COMMAND = "uv run python -m unittest discover -s tests -t . -v"
EXIT_WORDS = {"exit", "quit", "q", "/exit"}
METHODS = {"rag": "ordinary RAG", "graph": "GraphRAG"}
QUESTION_REQUEST_CAP = 3  # API requests per interactive question, retries and JSON re-asks included


class Session:
    """One interactive session. ``engines`` maps method -> (callable(question, progress)->AnswerResult, info)."""

    def __init__(self, engines, read=input, write=print, unavailable=None):
        self.engines, self.read, self.write = engines, read, write
        self.unavailable = unavailable or {}  # method -> why it cannot be used in this session
        self.method = None

    def choose_method(self, wanted=None):
        while True:
            name = (wanted or self.read(f"Method [{'/'.join(METHODS)}]: ")).strip().lower()
            wanted = None
            if name in EXIT_WORDS:
                return False
            if name in self.engines:
                self.method = name
                self.write(f"Method: {METHODS[name]}  |  model: {self.engines[name][1]['model']}")
                return True
            if name in METHODS:
                self.write(f"{METHODS[name]} is unavailable: {self.unavailable.get(name, 'not loaded')}")
            else:
                self.write(f"Unknown method {name!r}.")

    def show(self, result):
        mark = "VERIFIED CITATIONS" if result.verified else "UNVERIFIED"
        self.write(f"\n[{mark}] status: {result.status}\n{result.note}")
        if result.answer:
            self.write(f"\nAnswer: {result.answer}")
        for c in result.citations:
            self.write(f"\n  [{c.passage_id}] {c.source_url}\n  \"{c.text}\"")
        if result.unknown_ids:
            self.write(f"\n  Rejected IDs (not in the evidence sent): {', '.join(result.unknown_ids)}")
        self.show_graph(result)
        self.write(f"\nEvidence: {result.evidence_tokens}/{result.evidence_limit} tokens ({result.tokenizer})  |  "
                   f"model calls: {result.model_calls}  |  {result.elapsed_seconds:.1f}s\n")

    def show_graph(self, result):
        """GraphRAG only: which entities were linked and which relationships reached the model."""
        trace = result.graph_trace
        if not trace and not result.used_relations:
            return
        seeds = ", ".join(f"{s['name']} ({s['how']})" for s in trace.get("seeds", [])) or "none"
        self.write(f"\nGraph: linked entities: {seeds}; passages moved up by relationships: "
                   f"{len(trace.get('promoted', []))}")
        self.write(f"Graph relationships shown to the model ({len(result.used_relations)}); the cited passages, "
                   "not these hints, are the evidence:")
        for r in result.used_relations:
            self.write(f"  {r['edge_id']}  {r['text']}  [{r['passage_id']}] \"{r['quote']}\"")

    def command(self, line):
        """``/graph <entity>`` and ``/passage <ID>``: inspect the graph and the stored passages."""
        word, _, argument = line.partition(" ")
        info = self.engines[self.method][1]
        action = {"/graph": info.get("inspect"), "/passage": info.get("passage")}.get(word.lower())
        if action is None:
            self.write("Unknown or unavailable command. Commands: /method, /graph <entity>, /passage <ID>, exit.")
        elif not argument.strip():
            self.write(f"Usage: {word} <{'entity name' if word.lower() == '/graph' else 'passage ID'}>")
        else:
            for text in action(argument.strip()):
                self.write(text)

    def run(self, method=None):
        if not self.choose_method(method):
            return
        self.write("Ask a question. Commands: /method (switch), /graph <entity>, /passage <ID>, exit (quit).")
        while True:
            try:
                line = self.read("\nQuestion> ").strip()
            except EOFError:
                break
            if not line:
                continue
            if line.lower() in EXIT_WORDS:
                break
            if line.lower() == "/method":
                if not self.choose_method():
                    break
                continue
            if line.startswith("/"):
                self.command(line)
                continue
            engine, _info = self.engines[self.method]
            log.info("session question method=%s", self.method)
            try:
                self.show(engine(line, lambda message: self.write(f"  ... {message}")))
            except (LLMError, RuntimeError) as error:
                log.exception("question failed (%s): %s", type(error).__name__, error)
                self.write(f"The model call failed: {error}\nNo answer was produced. You can ask again or exit.")
        self.write("Bye.")


def setup_logging(run_id):
    (ROOT / "logs").mkdir(exist_ok=True)
    handler = logging.FileHandler(ROOT / "logs" / "ragsource.log", encoding="utf8")
    handler.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)s run={run_id} %(name)s %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)


@contextmanager
def stage(name):
    """Log the start, the duration and any failure of one start-up stage."""
    started = time.perf_counter()
    log.info("stage start: %s", name)
    try:
        yield
    except Exception:
        log.exception("stage failed: %s after %.2fs", name, time.perf_counter() - started)
        raise
    log.info("stage done: %s in %.2fs", name, time.perf_counter() - started)


def build_engines():
    """Wire the real components (needs the cached models, the saved index and OPENROUTER_API_KEY).

    Returns ``(engines, unavailable)``. Both methods share one model client, one embedder, one index,
    one tokenizer, one evidence limit and the same instructions; only the retrieval differs.
    """
    from dataclasses import replace

    from ragsource.answer import answer_question
    from ragsource.collection import load_collection
    from ragsource.embeddings import MiniLMEmbedder
    from ragsource.graph import GraphMismatch, load_graph, prompt_sha256
    from ragsource.graph_extract import INSTRUCTIONS
    from ragsource.graph_retrieve import GraphRetriever
    from ragsource.graph_view import inspect_entity, show_passage
    from ragsource.index import load_or_build
    from ragsource.llm import OpenRouterClient
    from ragsource.retrieve import make_retriever
    from ragsource.tokens import (GEMMA_LABEL, MODEL_NAME, MODEL_REVISION, TOKENIZER_LABEL,
                                  load_counter, load_gemma_counter)

    with stage("load collection"):
        documents, sha = load_collection()
    with stage("load embedding model"):
        embedder = MiniLMEmbedder()
    with stage("load or build vector index"):
        index, reused = load_or_build(ROOT / "index", documents, sha, embedder, load_counter(), MODEL_NAME,
                                      MODEL_REVISION, TOKENIZER_LABEL, 200)
    cap = RequestCap(QUESTION_REQUEST_CAP)
    llm = OpenRouterClient(transport=cap)
    with stage("load Gemma tokenizer"):
        retrieve, count = make_retriever(index, embedder, k=30), load_gemma_counter()

    def rag_engine(question, progress):
        cap.reset()
        return answer_question(question, retrieve, llm, count, GEMMA_LABEL, progress=progress)

    engines = {"rag": (rag_engine, {"model": llm.model, "index_reused": reused})}
    passages = {p["id"]: p for p in index.passages}
    engines["rag"][1]["passage"] = lambda pid: show_passage(passages, pid)
    unavailable = {}
    try:
        with stage("load graph"):
            graph = load_graph(ROOT / "index" / "graph.json",
                               {"collection_sha256": sha, "model": "google/gemma-4-31b-it",
                                "prompt_sha256": prompt_sha256(INSTRUCTIONS)})
            retriever = GraphRetriever(index, graph, embedder, k=30)

        def graph_engine(question, progress):
            cap.reset()
            result = answer_question(question, retriever, llm, count, GEMMA_LABEL, progress=progress)
            return replace(result, graph_trace=retriever.last_trace)

        engines["graph"] = (graph_engine, {"model": llm.model, "index_reused": reused, "passage": engines["rag"][1]["passage"],
                                           "inspect": lambda name: inspect_entity(graph, passages, name)})
    except GraphMismatch as reason:
        unavailable["graph"] = f"{reason}. Build it with: uv run python -m scripts.build_graph --full (paid) or --merge-only"
        log.warning("graph not loaded: %s", reason)
    return engines, unavailable


def load_env_file(path):
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                value = value.strip().strip('"\'')  # .env values may be quoted
                if value:
                    os.environ.setdefault(name.strip(), value)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ragsource", description="Ask questions about the cell-cycle collection with verified citations.",
        epilog=f"Run the offline unit tests with:\n  {TEST_COMMAND}\nFirst-time setup: uv sync && "
               "uv run python -m scripts.fetch_models  (key goes in .env, see .env.example)",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--method", choices=["rag", "graph"], help="skip the method prompt")
    args = parser.parse_args(argv)
    run_id = uuid.uuid4().hex[:8]
    setup_logging(run_id)
    load_env_file(ROOT / ".env")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    print(f"RAGSource (run {run_id}) - starting...")
    started = time.perf_counter()
    engines, unavailable = build_engines()
    log.info("ready in %.1fs methods=%s unavailable=%s", time.perf_counter() - started, list(engines), unavailable)
    Session(engines, unavailable=unavailable).run(args.method)


if __name__ == "__main__":
    main(sys.argv[1:])
