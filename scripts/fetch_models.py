"""Fetch the pinned tokenizer/model files that are missing from the local cache.

Run once on a fresh machine (needs network): uv run python -m scripts.fetch_models
Files already in the Hugging Face cache are not downloaded again. No model weights are
fetched for the answering model; only its tokenizer files (a few tens of MB).
"""
import logging

from huggingface_hub import snapshot_download

from ragsource.tokens import GEMMA_FILES, GEMMA_NAME, GEMMA_REVISION, MODEL_NAME, MODEL_REVISION

log = logging.getLogger("fetch_models")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for name, revision, patterns in (
        (MODEL_NAME, MODEL_REVISION, None),  # embedding model, skipped when cached
        (GEMMA_NAME, GEMMA_REVISION, GEMMA_FILES),  # tokenizer files only
    ):
        try:
            path = snapshot_download(name, revision=revision, allow_patterns=patterns, local_files_only=True)
            log.info("already cached: %s -> %s", name, path)
        except Exception:
            log.info("downloading %s (%s)", name, patterns or "all files")
            path = snapshot_download(name, revision=revision, allow_patterns=patterns)
            log.info("downloaded %s -> %s", name, path)


if __name__ == "__main__":
    main()
