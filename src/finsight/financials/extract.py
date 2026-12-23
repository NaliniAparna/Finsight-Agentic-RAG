"""Read key figures from the consolidated financial statements in the cleaned page text.

The four reports lay out their statements differently, so the code does not guess where a
figure is. config/financials.toml says, for every company and metric, which PDF page and
which row label to read. On that page, a row looks like this in the extracted text
(one cell per line; the note column may be filled, blank, or missing):

    Revenue from operations      <- the row label
    12                           <- note number (optional)
    2,55,324                     <- this year
    2,40,893                     <- last year
    Other income                 <- next row label: the row ends here

The row is every line after the label up to the next line that has words in it.
It must hold exactly two numbers (this year, last year), or a note followed by two numbers.
Anything else (one number, or a run of numbers from a wrapped total) is refused, and so is a pair
that looks like a note beside a single amount ("12", "2,55,324"). A refused figure is reported as an
error instead of being stored, so a wrong row cannot slip into the database.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

# Metric name -> (description, kind). kind "amount" is money; "per_share" is rupees per share.
METRICS = {
    "revenue": ("Revenue from operations", "amount"),
    "other_income": ("Other income", "amount"),
    "employee_benefit_expense": ("Employee benefit expenses", "amount"),
    "profit_before_tax": ("Profit before tax", "amount"),
    "profit_for_year": ("Profit for the year, including non-controlling interests", "amount"),
    "profit_attributable_to_owners": ("Profit for the year attributable to the company's shareholders", "amount"),
    "eps_basic": ("Basic earnings per share", "per_share"),
    "total_assets": ("Total assets", "amount"),
    "total_equity": ("Total equity, including non-controlling interests", "amount"),
    "cash_and_cash_equivalents": ("Cash and cash equivalents (balance sheet)", "amount"),
    "net_cash_from_operating_activities": ("Net cash generated from operating activities", "amount"),
}

# Rupee amounts are stored in crore. One crore = 10 million, so a figure in million is divided by 10.
TO_CRORE = {"crore": 1.0, "million": 0.1}
STANDARD_UNIT = {"amount": "₹ crore", "per_share": "₹ per share"}

# 2,55,324 | 1,281,852 | (1,272) | 12.56 | -    (Indian and international digit grouping)
_VALUE = re.compile(r"^\(?-?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?\)?$|^\(?-?\d+(?:\.\d+)?\)?$|^-$")
# Note references: 12 | 2.18 | 15(a) | 3.10(a) | 2.2, 2.4.2 and 2.21
_NOTE = re.compile(r"^\d+(?:\.\d+)*(?:\s*\([a-z]\))?(?:\s*(?:,|and)\s*\d+(?:\.\d+)*(?:\s*\([a-z]\))?)*$")


class ExtractionError(ValueError):
    """A figure could not be read safely. The message says which one and why."""


@dataclass(frozen=True)
class FigureSpec:
    company: str
    metric: str
    pdf_page: int
    label: str
    after: str | None = None          # read the label only after this line (for repeated labels)
    statement: str = ""


@dataclass(frozen=True)
class DocumentFigures:
    company: str
    fiscal_year: str                  # the report's year, e.g. "2024-25"; its prior year is the comparative
    prior_year: str
    currency_unit: str                # "crore" or "million", as printed in the statements
    basis: str
    specs: tuple[FigureSpec, ...]


@dataclass
class Figure:
    company: str
    fiscal_year: str
    metric: str
    value: float                      # in the standard unit (₹ crore, or ₹ per share)
    unit: str
    reported_value: float             # as printed in the report
    reported_unit: str
    statement: str
    basis: str
    pdf_page: int
    printed_page: int | None
    source_text: str                  # the row as it appears in the text: label and the two numbers


@dataclass
class ExtractionResult:
    figures: list[Figure] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def parse_value(token: str) -> float:
    """'2,55,324' -> 255324.0, '(1,272)' -> -1272.0, '-' -> 0.0."""
    t = token.strip()
    if not _VALUE.match(t):
        raise ValueError(f"not a number: {token!r}")
    if t == "-":
        return 0.0
    negative = t.startswith("(") and t.endswith(")")
    number = float(t.strip("()").replace(",", ""))
    return -number if negative else number


def _norm(text: str) -> str:
    return " ".join(text.split()).rstrip(":").strip().lower()


def find_label(lines: list[str], label: str, after: str | None = None) -> int:
    """Index of the line equal to label (ignoring case, spacing and a trailing colon).

    With after, only lines below the first line equal to after are searched.
    The label must appear exactly once in the searched part; otherwise the figure is ambiguous.
    """
    start = 0
    if after is not None:
        hits = [i for i, line in enumerate(lines) if _norm(line) == _norm(after)]
        if not hits:
            raise ExtractionError(f"anchor line {after!r} not found")
        start = hits[0] + 1
    target = _norm(label)
    hits = [i for i in range(start, len(lines)) if _norm(lines[i]) == target]
    if after is not None:
        hits = hits[:1]               # the first row below the anchor
    if not hits:
        raise ExtractionError(f"label {label!r} not found")
    if len(hits) > 1:
        raise ExtractionError(f"label {label!r} appears {len(hits)} times; add an 'after' anchor")
    return hits[0]


def row_values(lines: list[str], label_index: int) -> list[str]:
    """The number cells of the row that starts at label_index (notes and blank cells dropped)."""
    cells = []
    for line in lines[label_index + 1:]:
        cell = line.strip()
        if not cell:
            continue
        if _VALUE.match(cell) or _NOTE.match(cell):
            cells.append(cell)
            continue
        break                         # a line with words: the next row begins
    return cells


def _looks_like_note_beside_amount(a: str, b: str) -> bool:
    """True for pairs like ('12', '2,55,324') or ('2.18', '162,990'): a note and a single amount, not two years."""
    def grouped(x):
        return "," in x
    def note_like(x):
        return bool(re.fullmatch(r"\d{1,2}|\d+\.\d+", x.strip()))
    return (grouped(a) and note_like(b)) or (grouped(b) and note_like(a))


def read_row(lines: list[str], spec: FigureSpec) -> tuple[float, float, str]:
    """(this year, last year, source text) for one spec on its page's lines."""
    i = find_label(lines, spec.label, spec.after)
    cells = row_values(lines, i)
    if len(cells) == 3 and _NOTE.match(cells[0]):
        cells = cells[1:]             # note number, this year, last year
    if len(cells) != 2 or not all(_VALUE.match(c) for c in cells):
        raise ExtractionError(f"label {spec.label!r}: expected two numbers after it (plus an optional note), found {cells}")
    current, prior = cells
    if _looks_like_note_beside_amount(current, prior):
        raise ExtractionError(f"label {spec.label!r}: {cells} looks like a note number and one amount, not two years")
    source = f"{' '.join(lines[i].split())} | {current} | {prior}"
    return parse_value(current), parse_value(prior), source


def load_specs(path: Path) -> list[DocumentFigures]:
    """Read config/financials.toml and check that it names only known metrics."""
    with open(path, "rb") as f:
        data = tomllib.load(f)
    documents = []
    for doc in data.get("documents", []):
        if doc["currency_unit"] not in TO_CRORE:
            raise ValueError(f"{doc['company']}: currency_unit must be one of {sorted(TO_CRORE)}")
        specs = []
        for item in doc.get("figures", []):
            if item["metric"] not in METRICS:
                raise ValueError(f"{doc['company']}: unknown metric {item['metric']!r}")
            specs.append(FigureSpec(company=doc["company"], metric=item["metric"], pdf_page=int(item["pdf_page"]),
                                    label=item["label"], after=item.get("after"), statement=item.get("statement", "")))
        documents.append(DocumentFigures(doc["company"], doc["fiscal_year"], doc["prior_year"],
                                         doc["currency_unit"], doc.get("basis", ""), tuple(specs)))
    return documents


def load_pages(pages_file: Path) -> dict[int, dict]:
    """pdf_page -> page record, from a data_processed/<prefix>_pages.jsonl file."""
    pages = {}
    with open(pages_file, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                pages[int(rec["pdf_page"])] = rec
    return pages


def extract_document(doc: DocumentFigures, pages: dict[int, dict]) -> ExtractionResult:
    """Read every figure listed for one report. Problems are collected, not raised, so all are reported at once."""
    result = ExtractionResult()
    for spec in doc.specs:
        page = pages.get(spec.pdf_page)
        try:
            if page is None:
                raise ExtractionError(f"PDF page {spec.pdf_page} is not in the pages file")
            current, prior, source = read_row(page["text"].split("\n"), spec)
        except ExtractionError as err:
            result.errors.append(f"{doc.company} {spec.metric} (PDF page {spec.pdf_page}): {err}")
            continue
        kind = METRICS[spec.metric][1]
        factor = TO_CRORE[doc.currency_unit] if kind == "amount" else 1.0
        reported_unit = f"₹ {doc.currency_unit}" if kind == "amount" else "₹ per share"
        for year, value in ((doc.fiscal_year, current), (doc.prior_year, prior)):
            result.figures.append(Figure(
                company=doc.company, fiscal_year=year, metric=spec.metric,
                value=round(value * factor, 2), unit=STANDARD_UNIT[kind],
                reported_value=value, reported_unit=reported_unit,
                statement=spec.statement, basis=doc.basis,
                pdf_page=spec.pdf_page, printed_page=page.get("printed_page"),
                source_text=source,
            ))
    return result
