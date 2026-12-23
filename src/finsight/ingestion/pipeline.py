"""Run ingestion for every document in config/documents.toml.

For each PDF:
  load pages -> quality check -> clean text -> quality check -> chunk -> save JSONL
  -> embed (cached) -> store in ChromaDB.
A missing PDF is reported and skipped. Embeddings are saved to disk and reused when the
chunk IDs, the chunk text and the model have not changed, so re-running in Colab is quick.
A quality report for every document is written to data_processed/quality_report.json.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

from finsight.config import DocumentSpec, Settings
from finsight.embeddings import Embedder, SentenceTransformerEmbedder
from finsight.ingestion.chunker import Chunk, chunk_pages, document_prefix
from finsight.ingestion.pdf_loader import load_pdf
from finsight.ingestion.quality import text_quality
from finsight.ingestion.text_cleanup import clean_pages, load_vocabulary

log = logging.getLogger(__name__)


@dataclass
class DocumentReport:
    company: str
    fiscal_year: str
    file: str
    status: str = "pending"          # ok | missing | error
    pages: int = 0
    usable_pages: int = 0
    characters: int = 0
    chunks: int = 0
    stored: int = 0
    embeddings_reused: bool = False
    message: str = ""
    outputs: dict = field(default_factory=dict)
    cleanup: dict = field(default_factory=dict)
    quality_before: dict = field(default_factory=dict)
    quality_after: dict = field(default_factory=dict)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _embed_with_cache(chunks: list[Chunk], embedder: Embedder, cache_dir: Path, prefix: str):
    """Return (vectors, reused). The cache is valid only for the same chunk IDs, chunk text and model."""
    vec_path = cache_dir / f"{prefix}_embeddings.npy"
    meta_path = cache_dir / f"{prefix}_embeddings.json"
    ids = [c.chunk_id for c in chunks]
    text_hash = hashlib.sha256("\x00".join(c.text for c in chunks).encode("utf-8")).hexdigest()
    if vec_path.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("model") == embedder.name and meta.get("ids") == ids and meta.get("text_sha256") == text_hash:
            vectors = np.load(vec_path)
            if vectors.shape[0] == len(ids):
                return vectors, True
    vectors = embedder.encode([c.text for c in chunks])
    np.save(vec_path, vectors)
    meta_path.write_text(json.dumps({"model": embedder.name, "ids": ids, "text_sha256": text_hash}), encoding="utf-8")
    return vectors, False


def ingest_document(
    spec: DocumentSpec,
    settings: Settings,
    embedder: Embedder | None = None,
    collection=None,
) -> DocumentReport:
    report = DocumentReport(spec.company, spec.fiscal_year, spec.file)
    report.cleanup = {"inhibit_spaces": spec.inhibit_spaces, "repair_lost_t": spec.repair_lost_t}
    pdf_path = settings.raw_dir / spec.file
    if not pdf_path.is_file():
        report.status, report.message = "missing", f"PDF not found in {settings.raw_dir.name}/"
        log.warning("%s %s: %s", spec.company, spec.fiscal_year, report.message)
        return report

    try:
        prefix = document_prefix(spec.company, spec.fiscal_year)
        pages = load_pdf(pdf_path, spec.company, spec.fiscal_year, inhibit_spaces=spec.inhibit_spaces)
        report.quality_before = text_quality(pages, settings.min_page_chars)
        if settings.clean_text:
            vocabulary = load_vocabulary(settings.root / "config" / "vocabulary.txt") if spec.repair_lost_t else None
            pages, info = clean_pages(pages, repair_t=spec.repair_lost_t, vocabulary=vocabulary)
            report.cleanup.update(asdict(info))
        report.quality_after = text_quality(pages, settings.min_page_chars)
        for warning in report.quality_after["warnings"]:
            log.warning("%s %s: %s", spec.company, spec.fiscal_year, warning)
        chunks = chunk_pages(
            pages,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            min_page_chars=settings.min_page_chars,
            min_chunk_chars=settings.min_chunk_chars,
        )
        if not chunks:
            raise ValueError("No text could be extracted (is the PDF scanned images?)")

        out = settings.processed_dir
        pages_path, chunks_path = out / f"{prefix}_pages.jsonl", out / f"{prefix}_chunks.jsonl"
        _write_jsonl(pages_path, [p.to_dict() for p in pages])
        _write_jsonl(chunks_path, [c.to_dict() for c in chunks])

        report.pages = len(pages)
        report.usable_pages = sum(p.characters >= settings.min_page_chars for p in pages)
        report.characters = sum(p.characters for p in pages)
        report.chunks = len(chunks)
        report.outputs = {"pages": str(pages_path), "chunks": str(chunks_path)}

        if embedder is not None:
            vectors, report.embeddings_reused = _embed_with_cache(chunks, embedder, out, prefix)
            if collection is not None:
                from finsight.vector_store import replace_document

                report.stored = replace_document(collection, chunks, vectors, settings.upsert_batch_size)
        report.status = "ok"
    except Exception as error:  # one bad PDF should not stop the others
        report.status, report.message = "error", f"{type(error).__name__}: {error}"
        log.exception("%s %s failed", spec.company, spec.fiscal_year)
    return report


def _write_quality_report(out_dir: Path, reports: list[DocumentReport]) -> None:
    rows = {
        f"{r.company} {r.fiscal_year}": {
            "status": r.status, "cleanup": r.cleanup, "before": r.quality_before, "after": r.quality_after,
        }
        for r in reports if r.status != "missing"
    }
    if rows:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "quality_report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")


def run_ingestion(
    settings: Settings,
    skip_embeddings: bool = False,
    only: list[str] | None = None,
    embedder: Embedder | None = None,
    overrides: dict[str, dict] | None = None,
) -> list[DocumentReport]:
    """Ingest all listed documents (or only the named companies).

    overrides: per-company changes for this run only, for example
    {"TCS": {"inhibit_spaces": True}}. Permanent choices belong in config/documents.toml.
    """
    specs = settings.documents()
    if overrides:
        unknown = set(overrides) - {s.company for s in specs}
        if unknown:
            raise ValueError(f"Overrides for unknown companies: {sorted(unknown)}")
        specs = [replace(s, **overrides.get(s.company, {})) for s in specs]
    if only:
        wanted = {name.lower() for name in only}
        specs = [s for s in specs if s.company.lower() in wanted]
        if not specs:
            raise ValueError(f"No documents match {only}")

    collection = None
    if not skip_embeddings:
        embedder = embedder or SentenceTransformerEmbedder(
            settings.embedding_model, settings.embedding_batch_size, settings.normalize_embeddings
        )
        from finsight.vector_store import open_collection

        collection = open_collection(settings.chroma_dir, settings.collection_name, settings.distance)
    else:
        embedder = None

    reports = [ingest_document(spec, settings, embedder, collection) for spec in specs]
    _write_quality_report(settings.processed_dir, reports)
    for r in reports:
        log.info(
            "%-8s %s | %-7s | pages %d (usable %d) | chunks %d | stored %d%s",
            r.company, r.fiscal_year, r.status, r.pages, r.usable_pages, r.chunks, r.stored,
            f" | {r.message}" if r.message else "",
        )
    return reports


def restore_index_from_cache(settings: Settings, collection=None) -> dict[str, int]:
    """Fill the vector index from data_processed alone: the chunks files and the cached embeddings.

    No PDF is read and no embedding is computed, so a deployed copy (Docker, a demo server) needs only
    data_processed/, not data_raw/. Each document's cache must match its chunks exactly (same chunk IDs
    and the same text hash); otherwise a ValueError says which document to ingest again.
    Returns company -> records stored.
    """
    from finsight.vector_store import open_collection, replace_document

    if collection is None:
        collection = open_collection(settings.chroma_dir, settings.collection_name, settings.distance)
    out = settings.processed_dir
    stored = {}
    for spec in settings.documents():
        prefix = document_prefix(spec.company, spec.fiscal_year)
        chunks_path = out / f"{prefix}_chunks.jsonl"
        vec_path, meta_path = out / f"{prefix}_embeddings.npy", out / f"{prefix}_embeddings.json"
        missing = [p.name for p in (chunks_path, vec_path, meta_path) if not p.is_file()]
        if missing:
            raise ValueError(f"{spec.company}: missing {', '.join(missing)}; run ingestion first")
        with open(chunks_path, encoding="utf-8") as f:
            chunks = [Chunk(**json.loads(line)) for line in f if line.strip()]
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        text_hash = hashlib.sha256("\x00".join(c.text for c in chunks).encode("utf-8")).hexdigest()
        vectors = np.load(vec_path)
        if meta.get("model") != settings.embedding_model:
            raise ValueError(f"{spec.company}: cache was made with {meta.get('model')}, settings use {settings.embedding_model}")
        if meta.get("ids") != [c.chunk_id for c in chunks] or meta.get("text_sha256") != text_hash \
                or vectors.shape[0] != len(chunks):
            raise ValueError(f"{spec.company}: cached embeddings do not match the chunks file; run ingestion again")
        stored[spec.company] = replace_document(collection, chunks, vectors, settings.upsert_batch_size)
        log.info("%s: %d records restored from the embedding cache", spec.company, stored[spec.company])
    return stored
