"""Load settings from config/settings.toml and the document list from config/documents.toml.

Why: the old code had values such as 1701, 369 and page 283 typed into functions.
Here every setting is read from one file, so changing a value never means editing code.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


def find_project_root(start: Path | None = None) -> Path:
    """Return the project folder.

    Order: the FINSIGHT_HOME environment variable, otherwise the first parent
    folder (starting from `start`) that contains config/settings.toml.
    """
    env = os.getenv("FINSIGHT_HOME")
    if env:
        root = Path(env).expanduser().resolve()
        if not (root / "config" / "settings.toml").is_file():
            raise FileNotFoundError(f"FINSIGHT_HOME={root} has no config/settings.toml")
        return root

    here = (start or Path(__file__)).resolve()
    for folder in [here, *here.parents]:
        if (folder / "config" / "settings.toml").is_file():
            return folder
    raise FileNotFoundError(
        "Could not find config/settings.toml. Set FINSIGHT_HOME to the project folder."
    )


@dataclass(frozen=True)
class DocumentSpec:
    """One annual report listed in config/documents.toml."""

    company: str
    fiscal_year: str
    file: str
    inhibit_spaces: bool = False   # see pdf_loader.load_pdf
    repair_lost_t: bool = False    # see text_cleanup.repair_lost_t


@dataclass(frozen=True)
class Settings:
    root: Path
    raw_dir: Path
    processed_dir: Path
    chroma_dir: Path
    documents_file: Path
    min_page_chars: int
    chunk_size: int
    chunk_overlap: int
    min_chunk_chars: int
    clean_text: bool
    embedding_model: str
    embedding_batch_size: int
    normalize_embeddings: bool
    collection_name: str
    distance: str
    upsert_batch_size: int
    log_level: str

    def documents(self) -> list[DocumentSpec]:
        """Read and check the document list."""
        with open(self.documents_file, "rb") as f:
            data = tomllib.load(f)
        docs = []
        for i, item in enumerate(data.get("documents", []), start=1):
            missing = [k for k in ("company", "fiscal_year", "file") if not item.get(k)]
            if missing:
                raise ValueError(f"documents.toml entry {i} is missing: {', '.join(missing)}")
            docs.append(DocumentSpec(item["company"], item["fiscal_year"], item["file"],
                                     bool(item.get("inhibit_spaces", False)),
                                     bool(item.get("repair_lost_t", False))))
        return docs


def load_settings(root: Path | None = None) -> Settings:
    """Read config/settings.toml and check that the values make sense."""
    root = root or find_project_root()
    with open(root / "config" / "settings.toml", "rb") as f:
        cfg = tomllib.load(f)

    paths, ing, emb, vs = cfg["paths"], cfg["ingestion"], cfg["embeddings"], cfg["vector_store"]

    # The vector index can live outside the project folder. In Colab we put it on the
    # local disk, because ChromaDB's index files are not reliable on a Google Drive mount.
    chroma_override = os.getenv("FINSIGHT_CHROMA_DIR")
    chroma_dir = Path(chroma_override).expanduser() if chroma_override else root / paths["chroma_dir"]

    settings = Settings(
        root=root,
        raw_dir=root / paths["raw_dir"],
        processed_dir=root / paths["processed_dir"],
        chroma_dir=chroma_dir,
        documents_file=root / paths["documents_file"],
        min_page_chars=int(ing["min_page_chars"]),
        chunk_size=int(ing["chunk_size"]),
        chunk_overlap=int(ing["chunk_overlap"]),
        min_chunk_chars=int(ing.get("min_chunk_chars", 0)),
        clean_text=bool(ing.get("clean_text", True)),
        embedding_model=emb["model_name"],
        embedding_batch_size=int(emb["batch_size"]),
        normalize_embeddings=bool(emb["normalize"]),
        collection_name=vs["collection_name"],
        distance=vs["distance"],
        upsert_batch_size=int(vs["upsert_batch_size"]),
        log_level=cfg.get("logging", {}).get("level", "INFO"),
    )

    if settings.chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if not 0 <= settings.chunk_overlap < settings.chunk_size:
        raise ValueError("chunk_overlap must be at least 0 and smaller than chunk_size")
    if settings.distance not in {"cosine", "l2", "ip"}:
        raise ValueError("distance must be cosine, l2 or ip")
    return settings
