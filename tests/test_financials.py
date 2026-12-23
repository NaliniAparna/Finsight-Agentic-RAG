"""Tests for reading key figures from the statements and storing them in SQLite (Stage 3)."""

import json
from pathlib import Path

import pytest

from finsight.config import load_settings
from finsight.evaluation.questions import EvalQuestion, load_questions
from finsight.financials.checks import check_against_questions, check_complete, check_relations
from finsight.financials.extract import (
    METRICS, DocumentFigures, ExtractionError, FigureSpec, extract_document, find_label, load_specs, parse_value, read_row,
)
from finsight.financials.store import export_csv, extract_all, figures_table, query_financials, write_database

ROOT = Path(__file__).resolve().parents[1]

# Real layouts, copied from the cleaned text of each report (one cell per line).
TCS_ROWS = ["Revenue from operations", "12 ", "2,55,324", "2,40,893", "Other income", "13 ", "3,962 ", "4,422 ",
            "TOTAL INCOME", "2,59,286", "2,45,315", "PROFIT FOR THE YEAR", " 48,797 ", " 46,099 ",
            "Profit for the year attributable to: ", "Shareholders of the Company", " 48,553 ", "45,908 ",
            "Non-controlling interests", " 244 ", "191 ", " 48,797 ", " 46,099 ",
            "Other comprehensive income for the year attributable to:", "Shareholders of the Company", "571 ", "299 "]
INFOSYS_ROWS = ["Total assets", " ", " 1,48,903 ", " 1,37,814 ", "Consolidated Balance Sheet",
                "Depreciation and amortization expenses", "2.2, 2.4.2 and 2.21", " 4,812 ", " 4,678 ",
                "Deferred tax", "2.17", " (1,272)", " 1,104 ", "Basic (₹)", "2.23", " 64.50 ", " 63.39 "]
HCL_ROWS = ["(iii) Cash and cash equivalents", "3.10(a)", "8,245", "9,456", "(iv) Other bank balances",
            "Profit before tax", "23,261", "20,967", "IV", "Tax expense"]


def _spec(label, after=None, metric="revenue", page=1):
    return FigureSpec("TCS", metric, page, label, after)


# ---- reading one row ------------------------------------------------------

@pytest.mark.parametrize("token, value", [
    ("2,55,324", 255324), ("1,281,852", 1281852), ("(1,272)", -1272), ("12.56", 12.56), ("-", 0), (" 64.50 ", 64.5),
])
def test_parse_value(token, value):
    assert parse_value(token) == value


def test_parse_value_rejects_text():
    with pytest.raises(ValueError):
        parse_value("Note 12")


@pytest.mark.parametrize("rows, label, after, expected", [
    (TCS_ROWS, "Revenue from operations", None, (255324, 240893)),        # note number before the values
    (TCS_ROWS, "TOTAL INCOME", None, (259286, 245315)),                   # no note line at all
    (TCS_ROWS, "Shareholders of the Company", "Profit for the year attributable to:", (48553, 45908)),
    (INFOSYS_ROWS, "Total assets", None, (148903, 137814)),               # blank note cell
    (INFOSYS_ROWS, "Depreciation and amortization expenses", None, (4812, 4678)),  # note with "and"
    (INFOSYS_ROWS, "Deferred tax", None, (-1272, 1104)),                  # negative in brackets
    (INFOSYS_ROWS, "Basic (₹)", None, (64.50, 63.39)),                    # decimal note and decimal values
    (HCL_ROWS, "(iii) Cash and cash equivalents", None, (8245, 9456)),    # note "3.10(a)"
    (HCL_ROWS, "Profit before tax", None, (23261, 20967)),                # row ends at roman numeral "IV"
])
def test_read_row_layouts(rows, label, after, expected):
    current, prior, source = read_row(rows, _spec(label, after))
    assert (current, prior) == expected
    assert source.startswith(" ".join(label.split()))


def test_repeated_label_needs_anchor():
    with pytest.raises(ExtractionError, match="appears 2 times"):
        find_label(TCS_ROWS, "Shareholders of the Company")


def test_missing_label_and_missing_anchor():
    with pytest.raises(ExtractionError, match="not found"):
        find_label(TCS_ROWS, "Revenue")
    with pytest.raises(ExtractionError, match="anchor"):
        find_label(TCS_ROWS, "Shareholders of the Company", after="No such line")


def test_note_beside_one_amount_is_refused():
    # Only one year printed: the note "12" must not be taken as this year's revenue.
    with pytest.raises(ExtractionError, match="note number and one amount"):
        read_row(["Revenue from operations", "12", "2,55,324", "Other income"], _spec("Revenue from operations"))
    with pytest.raises(ExtractionError, match="two numbers"):
        read_row(["Revenue from operations", "2,55,324", "Other income"], _spec("Revenue from operations"))


def test_wrapped_total_is_refused():
    # "Non-controlling interests 244 191" is followed by the unlabelled total "48,797 46,099".
    with pytest.raises(ExtractionError, match="two numbers"):
        read_row(TCS_ROWS, _spec("Non-controlling interests"))


# ---- one document ---------------------------------------------------------

def _doc(unit="crore", specs=None):
    specs = specs or (FigureSpec("Wipro", "revenue", 5, "Revenue from operations", statement="P&L"),
                      FigureSpec("Wipro", "eps_basic", 5, "Basic"))
    return DocumentFigures("Wipro", "2024-25", "2023-24", unit, "Consolidated, Ind AS", tuple(specs))


def test_extract_document_converts_million_to_crore():
    pages = {5: {"pdf_page": 5, "printed_page": 19,
                 "text": "Revenue from operations\n22\n890,884\n897,603\nBasic\n12.56\n10.44\nDiluted"}}
    result = extract_document(_doc("million"), pages)
    assert not result.errors
    got = {(f.metric, f.fiscal_year): f for f in result.figures}
    rev = got[("revenue", "2024-25")]
    assert rev.value == 89088.4 and rev.unit == "₹ crore"
    assert rev.reported_value == 890884 and rev.reported_unit == "₹ million"
    assert rev.printed_page == 19 and rev.source_text == "Revenue from operations | 890,884 | 897,603"
    assert got[("revenue", "2023-24")].value == 89760.3
    assert got[("eps_basic", "2024-25")].value == 12.56            # per-share figures are not converted


def test_extract_document_collects_errors():
    result = extract_document(_doc(), {})
    assert len(result.errors) == 2 and "not in the pages file" in result.errors[0]
    assert result.figures == []


# ---- the database ---------------------------------------------------------

def _figures():
    pages = {5: {"pdf_page": 5, "printed_page": None,
                 "text": "Revenue from operations\n22\n890,884\n897,603\nBasic\n12.56\n10.44\nDiluted"}}
    return extract_document(_doc("million"), pages).figures


def test_write_and_query(tmp_path):
    db = write_database(_figures(), tmp_path / "out" / "financials.db")
    rows = query_financials(db, "wipro", "revenue")
    assert [r["fiscal_year"] for r in rows] == ["2024-25", "2023-24"]
    assert rows[0]["value"] == 89088.4 and rows[0]["pdf_page"] == 5
    assert query_financials(db, "Wipro Limited", "eps_basic", "2023-24")[0]["value"] == 10.44
    table = {r["metric"]: r for r in figures_table(db, "2024-25")}
    assert table["revenue"]["Wipro"] == 89088.4 and "Wipro" not in table["total_assets"]
    lines = export_csv(db, tmp_path / "financials.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("company,fiscal_year,metric,value") and len(lines) == 1 + 4


@pytest.mark.parametrize("company, metric, year, message", [
    ("Acme", "revenue", None, "Known companies: Wipro"),
    ("Wipro", "sales", None, "Known metrics:"),
    ("Wipro", "revenue", "2019-20", "Years available: 2024-25, 2023-24"),
])
def test_query_errors_list_valid_choices(tmp_path, company, metric, year, message):
    db = write_database(_figures(), tmp_path / "financials.db")
    with pytest.raises(ValueError, match=message):
        query_financials(db, company, metric, year)


def test_query_missing_database(tmp_path):
    with pytest.raises(FileNotFoundError, match="notebook 04"):
        query_financials(tmp_path / "none.db", "Wipro", "revenue")


# ---- checks ---------------------------------------------------------------

def test_checks_find_problems():
    figs = _figures()
    assert not check_complete(figs, ["Wipro"], ["2024-25"])[0].passed          # most metrics are missing
    # Make a figure read from the wrong row: profit before tax above revenue.
    pbt = [f for f in figs if f.metric == "revenue"]
    wrong = [type(f)(**{**f.__dict__, "metric": "profit_before_tax", "value": f.value * 2}) for f in pbt]
    rel = check_relations(figs + wrong)
    assert not any(r.passed for r in rel) and "profit_before_tax" in rel[0].detail
    q = EvalQuestion("WIP-01", "Wipro", "2024-25", "figure", "q", "₹890,000 million", (1,))
    match = check_against_questions(figs, [q], "2024-25")
    assert match and not match[0].passed


# ---- the project's own config and data ------------------------------------

def test_real_config_covers_every_company_and_metric():
    docs = load_specs(ROOT / "config" / "financials.toml")
    companies = {d.company for d in load_settings(ROOT).documents()}
    assert {d.company for d in docs} == companies
    for d in docs:
        metrics = [s.metric for s in d.specs]
        assert sorted(metrics) == sorted(METRICS), d.company


def test_real_figures_when_pages_are_available():
    """Runs in Colab, where data_processed holds the pages files; skipped elsewhere."""
    settings = load_settings(ROOT)
    if not any(settings.processed_dir.glob("*_pages.jsonl")):
        pytest.skip("no pages files in data_processed (run ingestion first)")
    result = extract_all(settings)
    assert result.errors == []
    companies = [d.company for d in settings.documents()]
    checks = (check_complete(result.figures, companies, ["2024-25", "2023-24"])
              + check_relations(result.figures)
              + check_against_questions(result.figures, load_questions(ROOT / "eval" / "questions.jsonl"), "2024-25"))
    assert [c for c in checks if not c.passed] == []
    assert json.dumps([c.detail for c in checks])          # details are plain text
