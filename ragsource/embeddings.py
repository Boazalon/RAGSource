"""Local embedding model (D-008). Loaded only from the local cache; never downloads."""
import numpy as np

from ragsource.tokens import MODEL_NAME, MODEL_REVISION


class MiniLMEmbedder:
    """Wraps the pinned all-MiniLM-L6-v2 model; vectors are L2-normalised float32."""

    name = MODEL_NAME
    revision = MODEL_REVISION

    def __init__(self):
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(MODEL_NAME, revision=MODEL_REVISION, local_files_only=True)

    def __call__(self, texts):
        vectors = self._model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)
