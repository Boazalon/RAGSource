"""Load the fixed document collection and verify it against the manifest."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CollectionError(Exception):
    """The saved documents do not match ``data/manifest.json``."""


def load_collection(root=ROOT):
    """Return ``(documents, collection_sha256)``; documents are dicts with doc_id, title, source_url, text."""
    root = Path(root)
    manifest = json.loads((root / "data" / "manifest.json").read_text(encoding="utf8"))
    documents = []
    for entry in manifest["documents"]:
        text = (root / "data" / "docs" / f"{entry['doc_id']}.txt").read_text(encoding="utf8")
        if hashlib.sha256(text.encode("utf8")).hexdigest() != entry["sha256"]:
            raise CollectionError(f"{entry['doc_id']} differs from the manifest hash")
        documents.append(
            {"doc_id": entry["doc_id"], "title": entry["title"], "source_url": entry["source_url"], "text": text}
        )
    combined = hashlib.sha256("".join(e["sha256"] for e in manifest["documents"]).encode()).hexdigest()
    if combined != manifest["collection_sha256"]:
        raise CollectionError("collection hash differs from the manifest")
    return documents, combined
