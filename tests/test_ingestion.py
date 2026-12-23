import json

import pytest

from conftest import FakeEmbedder, make_pdf
from finsight.config import load_settings
from finsight.ingestion.chunker import chunk_pages, document_prefix
from finsight.ingestion.pdf_loader import PageRecord, load_pdf
from finsight.ingestion.pipeline import run_ingestion


def page(text, n=1):
    return PageRecord("Infosys", "2024-25", "a.pdf", n, None, len(text.strip()), text)


# ---------- small pieces ----------
def test_document_prefix():
    assert document_prefix("Infosys", "2024-25") == "infosys_fy25"
    assert document_prefix("HCL Tech", "FY2025") == "hcltech_fy25"


def test_chunks_overlap_and_stay_on_page():
    text = "".join(chr(65 + i % 26) for i in range(2500))
    chunks = chunk_pages([page(text, 7)], chunk_size=1000, chunk_overlap=200)
    assert [c.char_start for c in chunks] == [0, 800, 1600, 2400]
    assert chunks[0].text[800:] == chunks[1].text[:200]          # 200-character overlap
    assert {c.pdf_page for c in chunks} == {7}
    assert chunks[0].chunk_id == "infosys_fy25_p7_c0"


def test_short_pages_skipped():
    chunks = chunk_pages([page("www.infosys.com"), page("x" * 300, 2)], min_page_chars=100)
    assert {c.pdf_page for c in chunks} == {2}


def test_min_chunk_chars_drops_tiny_tail():
    text = "y" * 805   # windows start at 0 and 800, so the second chunk is only 5 characters
    assert len(chunk_pages([page(text)], min_chunk_chars=0)) == 2
    assert len(chunk_pages([page(text)], min_chunk_chars=50)) == 1


# ---------- PDF reading ----------
def test_load_pdf(tmp_path):
    texts = [f"Report 2024-25\n{n + 10}\n" + "Revenue grew. " * 20 for n in range(1, 5)]
    pdf = make_pdf(tmp_path / "r.pdf", texts)
    pages = load_pdf(pdf, "Acme", "2024-25")
    assert [p.pdf_page for p in pages] == [1, 2, 3, 4]
    assert [p.printed_page for p in pages] == [11, 12, 13, 14]   # printed = PDF page + 10
    assert "Revenue grew" in pages[1].text


def test_load_pdf_inhibit_spaces_option(tmp_path):
    pdf = make_pdf(tmp_path / "r.pdf", ["Report 2024-25\nRevenue grew strongly."])
    assert "Revenue grew" in load_pdf(pdf, "Acme", "2024-25", inhibit_spaces=True)[0].text


def test_load_pdf_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_pdf(tmp_path / "nope.pdf", "Acme", "2024-25")


# ---------- whole pipeline ----------
def test_pipeline_skips_missing_and_writes_outputs(project):
    make_pdf(project / "data_raw" / "Infosys_Annual_Report_2024_25.pdf", ["Annual report\n" + "Cash flow text. " * 100] * 3)
    reports = run_ingestion(load_settings(project), skip_embeddings=True)
    status = {r.company: r.status for r in reports}
    assert status == {"Infosys": "ok", "TCS": "missing", "Wipro": "missing", "HCLTech": "missing"}
    rows = [json.loads(line) for line in open(project / "data_processed" / "infosys_fy25_chunks.jsonl")]
    assert len(rows) == reports[0].chunks > 0
    assert {"chunk_id", "pdf_page", "printed_page", "company", "text"} <= rows[0].keys()


def test_only_filter(project):
    with pytest.raises(ValueError):
        run_ingestion(load_settings(project), skip_embeddings=True, only=["Nobody"])


def test_overrides_apply_for_one_run(project):
    make_pdf(project / "data_raw" / "Infosys_Annual_Report_2024_25.pdf", ["Annual report\n" + "Cash flow text. " * 100] * 3)
    s = load_settings(project)
    reports = run_ingestion(s, skip_embeddings=True, only=["Infosys"], overrides={"Infosys": {"inhibit_spaces": True}})
    assert reports[0].status == "ok" and reports[0].cleanup["inhibit_spaces"] is True
    with pytest.raises(ValueError, match="unknown companies"):
        run_ingestion(s, skip_embeddings=True, overrides={"Nobody": {"inhibit_spaces": True}})


def test_quality_report_written(project):
    make_pdf(project / "data_raw" / "Infosys_Annual_Report_2024_25.pdf", ["Annual report\n" + "Cash flow text. " * 100] * 3)
    run_ingestion(load_settings(project), skip_embeddings=True)
    report = json.loads((project / "data_processed" / "quality_report.json").read_text())
    assert "Infosys 2024-25" in report and "after" in report["Infosys 2024-25"]
    assert "TCS 2024-25" not in report          # missing PDFs are not listed


def test_compare_spacing_on_clean_pdf(tmp_path):
    from finsight.ingestion.diagnostics import compare_spacing
    pdf = make_pdf(tmp_path / "r.pdf", ["The revenue of the company grew while other costs fell. " * 10])
    result = compare_spacing(pdf, [1])
    assert result["recommend_inhibit_spaces"] is False   # nothing to fix on a clean PDF


def test_restore_index_from_cache(project):
    """A deployed copy rebuilds the vector index from data_processed alone (no PDF, no embedding model)."""
    import json
    from finsight.ingestion.pipeline import restore_index_from_cache
    from finsight.vector_store import open_collection

    for company in ("Infosys", "TCS", "Wipro", "HCLTech"):
        make_pdf(project / "data_raw" / f"{company}_Annual_Report_2024_25.pdf",
                 [f"{company} annual report\n" + "Revenue text. " * 100] * 2)
    settings = load_settings(project)
    embedder = FakeEmbedder()
    embedder.name = settings.embedding_model                    # the cache records which model made it
    reports = run_ingestion(settings, embedder=embedder)
    assert all(r.status == "ok" for r in reports)
    for pdf in settings.raw_dir.glob("*.pdf"):
        pdf.unlink()                                            # prove the PDFs are not needed
    fresh = open_collection(project / "fresh_index", settings.collection_name, settings.distance)
    stored = restore_index_from_cache(settings, fresh)
    assert sum(stored.values()) == sum(r.chunks for r in reports) == fresh.count()

    meta_file = next(settings.processed_dir.glob("*_embeddings.json"))
    meta = json.loads(meta_file.read_text())
    meta["text_sha256"] = "changed"
    meta_file.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="do not match"):
        restore_index_from_cache(settings, fresh)
