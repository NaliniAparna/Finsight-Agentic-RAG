"""Compare text extraction with and without PyMuPDF's "inhibit spaces" option.

Some PDFs place every letter separately, and PyMuPDF inserts a space wherever it sees a gap,
giving "Reven u e" instead of "Revenue". The inhibit-spaces option stops that, but on other PDFs
it can glue real words together. So we measure both effects on sample pages and only recommend
the option when it clearly helps.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from finsight.ingestion.quality import _SPLIT_WORDS

LONG_TOKEN = 20  # an alphabetic "word" this long usually means words were glued together


def _metrics(text: str) -> dict:
    words = re.findall(r"[A-Za-z]+", text)
    n = max(len(words), 1)
    return {
        "split_words_per_1000": round(1000 * len(_SPLIT_WORDS.findall(text)) / n, 2),
        "glued_words_per_1000": round(1000 * sum(len(w) >= LONG_TOKEN for w in words) / n, 2),
    }


def compare_spacing(pdf_path: Path, pages: list[int]) -> dict:
    """Extract the given PDF pages (1-based) both ways and recommend a setting."""
    default_text, inhibit_text = [], []
    with pymupdf.open(pdf_path) as doc:
        for number in pages:
            page = doc[number - 1]
            default_text.append(page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT))
            inhibit_text.append(page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT | pymupdf.TEXT_INHIBIT_SPACES))

    default = _metrics("\n".join(default_text))
    inhibit = _metrics("\n".join(inhibit_text))
    helps = (
        default["split_words_per_1000"] > 0
        and inhibit["split_words_per_1000"] <= 0.5 * default["split_words_per_1000"]
        and inhibit["glued_words_per_1000"] <= 2 * default["glued_words_per_1000"] + 2
    )
    return {
        "default": default,
        "inhibit_spaces": inhibit,
        "recommend_inhibit_spaces": helps,
        "sample_default": default_text[0][:300],
        "sample_inhibit": inhibit_text[0][:300],
    }
