"""Measure how clean the extracted text of a document is.

Run on every document before and after clean-up, so a bad PDF is noticed at ingestion time
instead of showing up later as wrong answers. The TCS font problem was found this way.
"""

from __future__ import annotations

import re

from finsight.ingestion.pdf_loader import PageRecord
from finsight.ingestion.text_cleanup import count_broken_digits

# Non-ASCII characters that are normal in annual reports.
_NORMAL_NON_ASCII = set("’‘“”•–—₹™®©…°·●▪€£$")

# Very common words split by a stray space, a sign of spacing problems in extraction.
_SPLIT_WORDS = re.compile(r"\b(?:th e|wh ich|th at|th is|wh ile|oth er|th ey|th eir|wh en|wh ere|ov er|ev ery)\b")

# Warning levels.
MAX_ODD_PER_1000_CHARS = 1.0
MAX_SPLIT_PER_1000_WORDS = 2.0
MIN_PRINTED_PAGE_COVERAGE = 0.5


def text_quality(pages: list[PageRecord], min_page_chars: int = 100) -> dict:
    text = "\n".join(p.text for p in pages)
    n_chars = max(len(text), 1)
    words = max(len(re.findall(r"[A-Za-z]+", text)), 1)
    odd = sum(1 for ch in text if ord(ch) > 127 and ch not in _NORMAL_NON_ASCII)
    usable = [p for p in pages if p.characters >= min_page_chars]
    with_printed = sum(p.printed_page is not None for p in usable)

    report = {
        "pages": len(pages),
        "usable_pages": len(usable),
        "characters": sum(p.characters for p in pages),
        "broken_digit_symbols": count_broken_digits(text),
        "odd_chars_per_1000": round(1000 * odd / n_chars, 2),
        "split_words_per_1000": round(1000 * len(_SPLIT_WORDS.findall(text)) / words, 2),
        "printed_page_coverage": round(with_printed / len(usable), 2) if usable else 0.0,
    }
    warnings = []
    if report["broken_digit_symbols"]:
        warnings.append("digits extracted as wrong symbols")
    if report["odd_chars_per_1000"] > MAX_ODD_PER_1000_CHARS:
        warnings.append("many unusual characters")
    if report["split_words_per_1000"] > MAX_SPLIT_PER_1000_WORDS:
        warnings.append("words split by stray spaces")
    if report["printed_page_coverage"] < MIN_PRINTED_PAGE_COVERAGE:
        warnings.append("printed page numbers mostly not found")
    report["warnings"] = warnings
    return report
