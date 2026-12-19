"""Token counting with the cached MiniLM WordPiece tokenizer (D-010)."""
from tokenizers import Tokenizer

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
TOKENIZER_LABEL = "MiniLM WordPiece (estimate for the answering model)"

GEMMA_NAME = "google/gemma-4-31B-it"
GEMMA_REVISION = "842da3794eaa0b77d5f08bae87a17459d91ff475"
GEMMA_FILES = ["tokenizer.json", "tokenizer_config.json"]
GEMMA_LABEL = "Gemma 4 tokenizer (exact for the Gemma family; provider usage is the cross-check)"


def load_counter(path=None):
    """Return ``count_tokens(text) -> int`` using the pinned MiniLM tokenizer.

    The tokenizer file ships with truncation at 128 tokens and padding to 128 tokens.
    Both are switched off here: truncation would cap long counts at 128 and padding would
    report 128 for every short text. Loaded from the local cache only.
    """
    if path is None:
        from huggingface_hub import hf_hub_download

        path = hf_hub_download(
            MODEL_NAME, "tokenizer.json", revision=MODEL_REVISION, local_files_only=True
        )
    return _counter_from_file(path)


def _counter_from_file(path):
    tokenizer = Tokenizer.from_file(path)
    tokenizer.no_truncation()
    tokenizer.no_padding()

    def count_tokens(text):
        return len(tokenizer.encode(text, add_special_tokens=False).ids)

    return count_tokens


def load_gemma_counter(path=None):
    """Return ``count_tokens(text)`` for the answering model's own tokenizer (D-010)."""
    if path is None:
        from huggingface_hub import hf_hub_download

        path = hf_hub_download(
            GEMMA_NAME, "tokenizer.json", revision=GEMMA_REVISION, local_files_only=True
        )
    return _counter_from_file(path)
