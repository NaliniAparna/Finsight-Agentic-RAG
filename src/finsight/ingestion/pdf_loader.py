"""Read a PDF page by page and keep the facts needed for citations.

Each page record stores the company, fiscal year, file name, the PDF page number
(the number a PDF viewer shows) and the printed page number (the number printed on the page).

How the printed page is found (Stage 2a version):
1. On each page, collect "candidate" numbers: lines near the top or bottom that hold only a
   number, or a number next to the report title (HCLTech prints "93" then "HCLTech Annual Report 2024-25").
2. Across the whole document, find the usual gap between printed page and PDF page
   (Infosys +28, Wipro +14, HCLTech -7). Reports can have more than one numbering section,
   so every gap seen on at least 5% of pages is accepted.
3. A page gets a printed page only if one of its candidates matches an accepted gap.
   Otherwise it stays None: no guessing.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf

_NUMBER_ONLY = re.compile(r"^\s*(\d{1,4})\s*$")
_NUMBER_WITH_TITLE = re.compile(r"^\s*(\d{1,4})\s+\S.*annual report|annual report.*\D(\d{1,4})\s*$", re.IGNORECASE)
_EDGE_LINES = 6
MIN_OFFSET_SHARE = 0.05


@dataclass
class PageRecord:
    company: str
    fiscal_year: str
    source_file: str
    pdf_page: int
    printed_page: int | None
    characters: int
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


def page_number_candidates(text: str) -> list[int]:
    """Numbers near the top or bottom of a page that could be its printed page number."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    edge = lines[:_EDGE_LINES] + lines[-_EDGE_LINES:]
    found = []
    for line in edge:
        m = _NUMBER_ONLY.match(line)
        if m:
            found.append(int(m.group(1)))
            continue
        m = _NUMBER_WITH_TITLE.search(line)
        if m:
            found.append(int(m.group(1) or m.group(2)))
    return found


def assign_printed_pages(candidates: list[list[int]]) -> list[int | None]:
    """Pick each page's printed number using the gaps (offsets) common in the document."""
    offsets = Counter()
    for pdf_page, cands in enumerate(candidates, start=1):
        offsets.update({c - pdf_page for c in cands})
    n = max(len(candidates), 1)
    accepted = {off for off, count in offsets.items() if count / n >= MIN_OFFSET_SHARE and count >= 3}

    result: list[int | None] = []
    for pdf_page, cands in enumerate(candidates, start=1):
        matches = [c for c in cands if c - pdf_page in accepted]
        # if several match, prefer the most common gap
        result.append(max(matches, key=lambda c: offsets[c - pdf_page]) if matches else None)
    return result


def load_pdf(path: Path, company: str, fiscal_year: str, inhibit_spaces: bool = False) -> list[PageRecord]:
    """Extract the text of every page. Raises FileNotFoundError if the PDF is missing.

    inhibit_spaces: ask PyMuPDF not to insert spaces where it sees gaps between letters.
    Useful for PDFs that come out as "Reven u e"; set per document in documents.toml.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF not found: {path}")

    flags = pymupdf.TEXTFLAGS_TEXT | (pymupdf.TEXT_INHIBIT_SPACES if inhibit_spaces else 0)
    texts = []
    with pymupdf.open(path) as doc:
        for page in doc:
            texts.append(page.get_text("text", flags=flags))

    printed = assign_printed_pages([page_number_candidates(t) for t in texts])
    return [
        PageRecord(
            company=company,
            fiscal_year=fiscal_year,
            source_file=path.name,
            pdf_page=i,
            printed_page=printed[i - 1],
            characters=len(t.strip()),
            text=t,
        )
        for i, t in enumerate(texts, start=1)
    ]
