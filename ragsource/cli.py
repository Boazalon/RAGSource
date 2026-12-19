"""Interactive command-line interface: choose a method, ask questions, exit (requirement: repeated use)."""
import argparse
import logging
import os
import sys
import time
import uuid
from pathlib import Path

from ragsource.llm import LLMError

log = logging.getLogger("ragsource.cli")
ROOT = Path(__file__).resolve().parent.parent
TEST_COMMAND = "uv run python -m unittest discover -s tests -t . -v"
EXIT_WORDS = {"exit", "quit", "q", "/exit"}
METHODS = {"rag": "ordinary RAG"}  # GraphRAG is added with its own implementation


class Session:
    """One interactive session. ``engines`` maps method -> (callable(question, progress)->AnswerResult, info)."""

    def __init__(self, engines, read=input, write=print):
        self.engines, self.read, self.write = engines, read, write
        self.method = None

    def choose_method(self, wanted=None):
        while True:
            name = (wanted or self.read(f"Method [{'/'.join(METHODS)}, graph (not available yet)]: ")).strip().lower()
            wanted = None
            if name in EXIT_WORDS:
                return False
            if name in self.engines:
                self.method = name
                self.write(f"Method: {METHODS[name]}  |  model: {self.engines[name][1]['model']}")
                return True
            self.write("GraphRAG is not implemented yet." if name == "graph" else f"Unknown method {name!r}.")

    def show(self, result):
        mark = "VERIFIED CITATIONS" if result.verified else "UNVERIFIED"
        self.write(f"\n[{mark}] status: {result.status}\n{result.note}")
        if result.answer:
            self.write(f"\nAnswer: {result.answer}")
        for c in result.citations:
            self.write(f"\n  [{c.passage_id}] {c.source_url}\n  \"{c.text}\"")
        if result.unknown_ids:
            self.write(f"\n  Rejected IDs (not in the evidence sent): {', '.join(result.unknown_ids)}")
        self.write(f"\nEvidence: {result.evidence_tokens}/{result.evidence_limit} tokens ({result.tokenizer})  |  "
                   f"model calls: {result.model_calls}  |  {result.elapsed_seconds:.1f}s\n")

    def run(self, method=None):
        if not self.choose_method(method):
            return
        self.write("Ask a question. Commands: /method (switch), exit (quit).")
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
            engine, _info = self.engines[self.method]
            try:
                self.show(engine(line, lambda message: self.write(f"  ... {message}")))
            except (LLMError, RuntimeError) as error:
                log.error("question failed: %s", error)
                self.write(f"The model call failed: {error}\nNo answer was produced. You can ask again or exit.")
        self.write("Bye.")


def setup_logging(run_id):
    (ROOT / "logs").mkdir(exist_ok=True)
    handler = logging.FileHandler(ROOT / "logs" / "ragsource.log", encoding="utf8")
    handler.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)s run={run_id} %(name)s %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)


def build_rag_engine():
    """Wire the real components (needs the cached models, the saved index and OPENROUTER_API_KEY)."""
    from ragsource.answer import answer_question
    from ragsource.collection import load_collection
    from ragsource.embeddings import MiniLMEmbedder
    from ragsource.index import load_or_build
    from ragsource.llm import OpenRouterClient
    from ragsource.retrieve import make_retriever
    from ragsource.tokens import (GEMMA_LABEL, MODEL_NAME, MODEL_REVISION, TOKENIZER_LABEL,
                                  load_counter, load_gemma_counter)

    documents, sha = load_collection()
    embedder = MiniLMEmbedder()
    index, reused = load_or_build(ROOT / "index", documents, sha, embedder, load_counter(), MODEL_NAME,
                                  MODEL_REVISION, TOKENIZER_LABEL, 200)
    llm = OpenRouterClient()
    retrieve, count = make_retriever(index, embedder, k=30), load_gemma_counter()

    def engine(question, progress):
        return answer_question(question, retrieve, llm, count, GEMMA_LABEL, progress=progress)

    return engine, {"model": llm.model, "index_reused": reused}


def load_env_file(path):
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                if value.strip():
                    os.environ.setdefault(name.strip(), value.strip())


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
    engine, info = build_rag_engine()
    log.info("ready in %.1fs index_reused=%s", time.perf_counter() - started, info["index_reused"])
    Session({"rag": (engine, info)}).run(args.method)


if __name__ == "__main__":
    main(sys.argv[1:])
