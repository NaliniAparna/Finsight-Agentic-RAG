import logging

from finsight.ingestion.pdf_loader import PageRecord, assign_printed_pages, page_number_candidates
from finsight.ingestion.quality import text_quality
from finsight.logging_setup import setup_logging


def page(text, n=1, printed=None):
    return PageRecord("X", "2024-25", "x.pdf", n, printed, len(text.strip()), text)


# ---------- printed page numbers ----------
def test_candidates_number_line_and_title_line():
    assert 58 in page_number_candidates("Infosys Integrated Annual Report 2024-25\n58\nDear Members")
    assert 93 in page_number_candidates("text\nmore text\nHCLTech Annual Report 2024-25 93")
    assert 53 in page_number_candidates("body\n53 HCLTech Annual Report 2024-25")


def test_offsets_found_per_document_and_noise_ignored():
    # printed page = pdf page - 7 (like HCLTech), plus one stray note number on page 5
    cands = [[p - 7] for p in range(1, 41)]
    cands[4] = [3]
    printed = assign_printed_pages(cands)
    assert printed[19] == 13                     # pdf 20 -> printed 13
    assert printed[4] is None                    # "3" does not fit the document's pattern


def test_no_candidates_gives_none():
    assert assign_printed_pages([[], [], []]) == [None, None, None]


# ---------- quality report ----------
def test_quality_flags_broken_text():
    broken = [page("Reven u e of th e year was ༤2ϱϱ,32ϰ crore " * 30, n, None) for n in range(1, 4)]
    q = text_quality(broken)
    assert q["broken_digit_symbols"] > 0
    assert "digits extracted as wrong symbols" in q["warnings"]
    assert "words split by stray spaces" in q["warnings"]


def test_quality_clean_text_has_no_warnings():
    clean = [page("Revenue from operations was ₹1,62,990 crore in the year. " * 30, n, n + 28) for n in range(1, 4)]
    assert text_quality(clean)["warnings"] == []


# ---------- logging ----------
def test_logging_configures_only_project_logger():
    setup_logging("INFO")
    setup_logging("DEBUG")
    log = logging.getLogger("finsight")
    assert sum(getattr(h, "_finsight", False) for h in log.handlers) == 1
    assert log.propagate is False and log.level == logging.DEBUG
    setup_logging("INFO")
