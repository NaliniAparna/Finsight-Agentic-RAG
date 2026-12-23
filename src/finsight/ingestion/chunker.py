"""Split page text into overlapping chunks, one page at a time.

Chunks never cross a page boundary, so every chunk has exactly one page number to cite.
With the default settings (1,000 characters, 200 overlap, skip pages under 100 characters)
this reproduces the original project's 1,701 Infosys chunks exactly, with the same IDs.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from finsight.ingestion.pdf_loader import PageRecord


@dataclass
class Chunk:
    chunk_id: str
    company: str
    fiscal_year: str
    source_file: str
    pdf_page: int
    printed_page: int | None
    char_start: int
    text: str

    def to_dict(self) -> dict:
        return asdict(self)

    def metadata(self) -> dict:
        """Metadata stored next to the vector. Chroma accepts only str, int, float, bool."""
        meta = {
            "company": self.company,
            "fiscal_year": self.fiscal_year,
            "source_file": self.source_file,
            "pdf_page": self.pdf_page,
            "char_start": self.char_start,
        }
        if self.printed_page is not None:
            meta["printed_page"] = self.printed_page
        return meta


def document_prefix(company: str, fiscal_year: str) -> str:
    """'Infosys', '2024-25' -> 'infosys_fy25' (used in chunk IDs and file names)."""
    slug = re.sub(r"[^a-z0-9]+", "", company.lower())
    year_end = re.findall(r"\d+", fiscal_year)
    if not slug or not year_end:
        raise ValueError(f"Cannot build an ID from company={company!r}, fiscal_year={fiscal_year!r}")
    return f"{slug}_fy{year_end[-1][-2:]}"


def chunk_pages(
    pages: list[PageRecord],
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    min_page_chars: int = 100,
    min_chunk_chars: int = 0,
) -> list[Chunk]:
    """Cut each usable page into windows of `chunk_size` characters that overlap by `chunk_overlap`."""
    if chunk_size <= 0 or not 0 <= chunk_overlap < chunk_size:
        raise ValueError("Need chunk_size > 0 and 0 <= chunk_overlap < chunk_size")
    step = chunk_size - chunk_overlap

    chunks: list[Chunk] = []
    for page in pages:
        if page.characters < min_page_chars:
            continue  # cover pages, blank pages, a page with only a web address
        prefix = document_prefix(page.company, page.fiscal_year)
        text = page.text
        for start in range(0, len(text), step):
            piece = text[start:start + chunk_size].strip()
            if not piece or len(piece) < min_chunk_chars:
                continue
            chunks.append(
                Chunk(
                    chunk_id=f"{prefix}_p{page.pdf_page}_c{start}",
                    company=page.company,
                    fiscal_year=page.fiscal_year,
                    source_file=page.source_file,
                    pdf_page=page.pdf_page,
                    printed_page=page.printed_page,
                    char_start=start,
                    text=piece,
                )
            )
    return chunks
