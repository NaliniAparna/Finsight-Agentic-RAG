"""Clean-up tests. The broken examples are copied from the real TCS FY2024-25 extraction."""

from finsight.ingestion.pdf_loader import PageRecord
from finsight.ingestion.text_cleanup import (
    BROKEN_FONT_THRESHOLD,
    clean_pages,
    common_cleanup,
    repair_broken_font,
)

# Real lines from the TCS report as extracted by PyMuPDF.
TCS_TABLE = "Revenue from operations\n255, 3 24\n1 00. 0\n6 . 0\n2ϰ0,893\n1 00. 0"
TCS_SENTENCE = "an annual rev enue of \n༤2ϱϱ,32ϰ crore in FY 2025"
TCS_MARGIN = "operating margin of 2ϰ.3й, a"
TCS_REGULATION = "Regulation ϯϲ\u037eϯͿ of the SEBI"   # U+037E looks like ";"


def page(text, n=1, company="TCS"):
    return PageRecord(company, "2024-25", "x.pdf", n, None, len(text.strip()), text)


def test_table_numbers_repaired():
    text, replaced, fixed = repair_broken_font(TCS_TABLE)
    assert "255,324" in text and "100.0" in text and "6.0" in text and "240,893" in text
    assert replaced >= 1 and fixed >= 3


def test_rupee_percent_brackets_repaired():
    assert "₹255,324 crore" in repair_broken_font(TCS_SENTENCE)[0]
    assert "24.3%" in repair_broken_font(TCS_MARGIN)[0]
    assert "36(3)" in repair_broken_font(TCS_REGULATION)[0]


def test_lines_with_words_keep_their_spaces():
    text = repair_broken_font("growth of 5. 1% over 2 years")[0]
    assert text == "growth of 5. 1% over 2 years"


def test_year_header_not_merged():
    assert repair_broken_font("2025 2024")[0] == "2025 2024"


def test_common_cleanup():
    assert common_cleanup("ﬁnancial\u00a0year eﬀort") == "financial year effort"


def test_repair_only_when_document_is_broken():
    broken = [page(TCS_TABLE + "\n" + "ϰ" * BROKEN_FONT_THRESHOLD)]
    cleaned, info = clean_pages(broken)
    assert info.broken_font and "255,324" in cleaned[0].text

    clean_doc = [page("Revenue 2,55,324 crore. Greek kappa ϰ appears once.", company="Infosys")]
    cleaned, info = clean_pages(clean_doc)
    assert not info.broken_font
    assert "ϰ" in cleaned[0].text          # a clean document is not "repaired"


def test_characters_recounted_after_cleanup():
    cleaned, _ = clean_pages([page("ﬁ" * 10)])
    assert cleaned[0].characters == 20
