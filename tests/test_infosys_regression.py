"""Checks against the real Infosys report, when it is present in data_raw/.

These numbers come from the original project and were re-verified in the audit:
369 pages, 367 usable, 1,213,475 characters, 1,701 chunks, and the cash-flow figures on PDF page 283.
"""

import pytest

from conftest import PROJECT_ROOT
from finsight.ingestion.chunker import chunk_pages
from finsight.ingestion.pdf_loader import load_pdf

PDF = PROJECT_ROOT / "data_raw" / "Infosys_Annual_Report_2024_25.pdf"
pytestmark = pytest.mark.skipif(not PDF.is_file(), reason="Infosys PDF not in data_raw/")


@pytest.fixture(scope="module")
def pages():
    return load_pdf(PDF, "Infosys", "2024-25")


def test_page_counts(pages):
    assert len(pages) == 369
    assert sum(p.characters >= 100 for p in pages) == 367
    assert sum(p.characters for p in pages) == 1_213_475


def test_same_1701_chunks_as_original(pages):
    chunks = chunk_pages(pages)
    assert len(chunks) == 1701
    ids = {c.chunk_id for c in chunks}
    assert "infosys_fy25_p283_c1600" in ids and len(ids) == 1701


def test_cash_flow_chunk_and_page_numbers(pages):
    chunk = next(c for c in chunk_pages(pages) if c.chunk_id == "infosys_fy25_p283_c1600")
    assert "35,694" in chunk.text and "25,210" in chunk.text
    assert chunk.printed_page == 311          # PDF page 283 is printed page 311
    assert pages[29].printed_page == 58       # PDF page 30 is printed page 58


def test_cleanup_leaves_infosys_essentially_unchanged(pages):
    from finsight.ingestion.text_cleanup import clean_pages
    cleaned, info = clean_pages(pages)
    assert not info.broken_font                      # Infosys has no broken font
    chunks = chunk_pages(cleaned)
    assert 1695 <= len(chunks) <= 1710               # only ligatures and odd spaces change
    assert any(c.pdf_page == 283 and "35,694" in c.text and "25,210" in c.text for c in chunks)
