"""Store chunks and their vectors in ChromaDB.

Changes from the original project:
- No fixed record count. Each document is replaced as a unit, so adding a second
  company or re-running ingestion never breaks the app.
- The check after writing compares the stored count for THIS document with the number
  of chunks just written.
"""

from __future__ import annotations

import logging
from pathlib import Path

import chromadb
import numpy as np

from finsight.ingestion.chunker import Chunk

log = logging.getLogger(__name__)


def open_collection(chroma_dir: Path, name: str, distance: str = "cosine"):
    """Open (or create) the persistent collection."""
    Path(chroma_dir).mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    return client.get_or_create_collection(name=name, metadata={"hnsw:space": distance})


def replace_document(collection, chunks: list[Chunk], vectors: np.ndarray, batch_size: int = 100) -> int:
    """Delete any old chunks of this document, then add the new ones. Returns the stored count."""
    if not chunks:
        raise ValueError("No chunks to store")
    if len(chunks) != len(vectors):
        raise ValueError(f"{len(chunks)} chunks but {len(vectors)} vectors")
    sources = {c.source_file for c in chunks}
    if len(sources) != 1:
        raise ValueError("replace_document() expects chunks from one PDF")
    source = sources.pop()

    existing = collection.get(limit=1, include=["embeddings"])
    if existing["ids"] and len(existing["embeddings"][0]) != vectors.shape[1]:
        raise ValueError(
            f"The index holds vectors of size {len(existing['embeddings'][0])}, but these are size "
            f"{vectors.shape[1]}. The index was built with a different embedding model. "
            "Delete the index folder and run ingestion again."
        )

    collection.delete(where={"source_file": source})
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start:start + batch_size]
        collection.add(
            ids=[c.chunk_id for c in batch],
            documents=[c.text for c in batch],
            embeddings=vectors[start:start + len(batch)].tolist(),
            metadatas=[c.metadata() for c in batch],
        )

    stored = len(collection.get(where={"source_file": source}, include=[])["ids"])
    if stored != len(chunks):
        raise RuntimeError(f"{source}: wrote {len(chunks)} chunks but {stored} are stored")
    log.info("%s: %d chunks stored", source, stored)
    return stored
