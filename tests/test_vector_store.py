"""ChromaDB tests with a fake embedder (no model download needed)."""

import numpy as np
import pytest

from conftest import FakeEmbedder, make_pdf
from finsight.config import load_settings
from finsight.ingestion.pipeline import run_ingestion
from finsight.vector_store import open_collection


def _two_companies(project):
    make_pdf(project / "data_raw" / "Infosys_Annual_Report_2024_25.pdf", ["Infosys report\n" + "Infosys revenue. " * 80] * 2)
    make_pdf(project / "data_raw" / "TCS_Annual_Report_2024_25.pdf", ["TCS report\n" + "TCS revenue. " * 80] * 3)


def test_two_companies_indexed_and_filterable(project, fake_embedder):
    _two_companies(project)
    s = load_settings(project)
    reports = {r.company: r for r in run_ingestion(s, embedder=fake_embedder)}
    assert reports["Infosys"].stored == reports["Infosys"].chunks
    assert reports["TCS"].stored == reports["TCS"].chunks

    col = open_collection(s.chroma_dir, s.collection_name)
    assert col.count() == reports["Infosys"].chunks + reports["TCS"].chunks
    hits = col.query(query_embeddings=fake_embedder.encode(["revenue"]).tolist(), n_results=3,
                     where={"company": "TCS"}, include=["metadatas"])
    assert {m["company"] for m in hits["metadatas"][0]} == {"TCS"}


def test_rerun_replaces_instead_of_duplicating(project, fake_embedder):
    _two_companies(project)
    s = load_settings(project)
    first = run_ingestion(s, embedder=fake_embedder)
    second = run_ingestion(s, embedder=fake_embedder)
    col = open_collection(s.chroma_dir, s.collection_name)
    assert col.count() == sum(r.chunks for r in first)
    assert all(r.embeddings_reused for r in second if r.status == "ok")   # cache hit, no re-embedding


def test_different_vector_size_gives_clear_error(project):
    _two_companies(project)
    s = load_settings(project)
    run_ingestion(s, only=["Infosys"], embedder=FakeEmbedder(dim=16))
    col = open_collection(s.chroma_dir, s.collection_name)
    from finsight.ingestion.chunker import Chunk
    from finsight.vector_store import replace_document
    chunk = Chunk("tcs_fy25_p1_c0", "TCS", "2024-25", "t.pdf", 1, None, 0, "text")
    with pytest.raises(ValueError, match="different embedding model"):
        replace_document(col, [chunk], np.ones((1, 384), dtype=np.float32))
