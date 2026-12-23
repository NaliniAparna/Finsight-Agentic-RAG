"""Build the SQLite database of key figures and query it.

Table "financials": one row per company, year and metric, with the source page and the
row text it was read from, so every number can be cited. Table "metrics" describes each metric.
"""

from __future__ import annotations

import csv
import shutil
import sqlite3
import tempfile
from dataclasses import asdict
from pathlib import Path

from finsight.config import Settings
from finsight.financials.extract import METRICS, Figure, ExtractionResult, extract_document, load_pages, load_specs
from finsight.ingestion.chunker import document_prefix

SCHEMA = """
CREATE TABLE metrics (
    metric      TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    kind        TEXT NOT NULL
);
CREATE TABLE financials (
    company        TEXT NOT NULL,
    fiscal_year    TEXT NOT NULL,
    metric         TEXT NOT NULL REFERENCES metrics(metric),
    value          REAL NOT NULL,
    unit           TEXT NOT NULL,
    reported_value REAL NOT NULL,
    reported_unit  TEXT NOT NULL,
    statement      TEXT,
    basis          TEXT,
    pdf_page       INTEGER NOT NULL,
    printed_page   INTEGER,
    source_text    TEXT NOT NULL,
    PRIMARY KEY (company, fiscal_year, metric)
);
"""

# Other names people use for the companies.
COMPANY_ALIASES = {
    "infosys limited": "Infosys",
    "tata consultancy services": "TCS",
    "wipro limited": "Wipro",
    "hcl": "HCLTech",
    "hcl tech": "HCLTech",
    "hcl technologies": "HCLTech",
}


def extract_all(settings: Settings, specs_file: Path | None = None) -> ExtractionResult:
    """Read every figure in config/financials.toml from the pages files that ingestion wrote."""
    specs_file = specs_file or settings.root / "config" / "financials.toml"
    total = ExtractionResult()
    for doc in load_specs(specs_file):
        pages_file = settings.processed_dir / f"{document_prefix(doc.company, doc.fiscal_year)}_pages.jsonl"
        if not pages_file.exists():
            total.errors.append(f"{doc.company}: {pages_file.name} not found; run ingestion first")
            continue
        result = extract_document(doc, load_pages(pages_file))
        total.figures.extend(result.figures)
        total.errors.extend(result.errors)
    return total


def write_database(figures: list[Figure], db_path: Path) -> Path:
    """Write a fresh database. It is built in a temporary folder and then copied into place,
    because SQLite can misbehave on a Google Drive mount (the same reason the vector index lives on local disk)."""
    db_path = Path(db_path)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "financials.db"
        con = sqlite3.connect(tmp_db)
        try:
            con.executescript(SCHEMA)
            con.executemany("INSERT INTO metrics VALUES (?, ?, ?)",
                            [(m, desc, kind) for m, (desc, kind) in METRICS.items()])
            rows = [asdict(f) for f in figures]
            con.executemany(
                "INSERT INTO financials VALUES (:company, :fiscal_year, :metric, :value, :unit, :reported_value, "
                ":reported_unit, :statement, :basis, :pdf_page, :printed_page, :source_text)", rows)
            con.commit()
        finally:
            con.close()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp_db, db_path)
    return db_path


def _connect(db_path: Path) -> sqlite3.Connection:
    if not Path(db_path).exists():
        raise FileNotFoundError(f"{db_path} not found; build it first (notebook 04)")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def resolve_company(con: sqlite3.Connection, company: str) -> str:
    """Match a company name without caring about case, or by a known alias. Raises ValueError listing valid names."""
    known = [r[0] for r in con.execute("SELECT DISTINCT company FROM financials ORDER BY company")]
    wanted = company.strip().lower()
    for name in known:
        if name.lower() == wanted:
            return name
    alias = COMPANY_ALIASES.get(wanted)
    if alias in known:
        return alias
    raise ValueError(f"Unknown company {company!r}. Known companies: {', '.join(known)}")


def query_financials(db_path: Path, company: str, metric: str, fiscal_year: str | None = None) -> list[dict]:
    """Figures for one company and metric, newest year first (or one year if fiscal_year is given).

    Each result carries the value, its unit, the figure as printed, and the source page and row text.
    Raises ValueError with the valid choices when the company, metric or year is not in the database,
    so a caller (later, the agent) can correct itself instead of guessing.
    """
    con = _connect(db_path)
    try:
        name = resolve_company(con, company)
        metrics = [r[0] for r in con.execute("SELECT metric FROM metrics ORDER BY metric")]
        if metric not in metrics:
            raise ValueError(f"Unknown metric {metric!r}. Known metrics: {', '.join(metrics)}")
        sql = "SELECT * FROM financials WHERE company = ? AND metric = ?"
        args = [name, metric]
        if fiscal_year is not None:
            sql += " AND fiscal_year = ?"
            args.append(fiscal_year)
        rows = [dict(r) for r in con.execute(sql + " ORDER BY fiscal_year DESC", args)]
        if not rows and fiscal_year is not None:
            years = [r[0] for r in con.execute(
                "SELECT DISTINCT fiscal_year FROM financials WHERE company = ? ORDER BY fiscal_year DESC", [name])]
            raise ValueError(f"No {metric} for {name} in {fiscal_year}. Years available: {', '.join(years)}")
        return rows
    finally:
        con.close()


def figures_table(db_path: Path, fiscal_year: str) -> list[dict]:
    """All metrics for all companies in one year: one dict per metric, one key per company."""
    con = _connect(db_path)
    try:
        rows = con.execute("SELECT company, metric, value FROM financials WHERE fiscal_year = ?", [fiscal_year]).fetchall()
    finally:
        con.close()
    table: dict[str, dict] = {m: {"metric": m} for m in METRICS}
    for r in rows:
        table[r["metric"]][r["company"]] = r["value"]
    return list(table.values())


def export_csv(db_path: Path, csv_path: Path) -> Path:
    """Write the whole financials table to a CSV file (easy to open in a spreadsheet)."""
    con = _connect(db_path)
    try:
        cur = con.execute("SELECT * FROM financials ORDER BY company, metric, fiscal_year DESC")
        header = [d[0] for d in cur.description]
        rows = cur.fetchall()
    finally:
        con.close()
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows([tuple(r) for r in rows])
    return Path(csv_path)
