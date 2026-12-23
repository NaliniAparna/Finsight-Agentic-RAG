"""Checks that the extracted figures are complete and make sense.

Three kinds of check:
1. Complete: every company has every metric for both years.
2. Consistent: relations that must hold in any set of accounts (profit before tax is below revenue,
   profit for the shareholders is not above profit for the year, equity is below total assets, ...).
   A figure read from the wrong row usually breaks one of these.
3. Agrees with the text: figures and growth rates that the test questions (eval/questions.jsonl) quote
   from the narrative pages of each report must match the statements.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from finsight.evaluation.questions import EvalQuestion
from finsight.financials.extract import METRICS, Figure

# (larger metric, smaller metric, how the smaller may relate: "<" strictly below, "<=" not above)
RELATIONS = [
    ("revenue", "profit_before_tax", "<"),
    ("revenue", "employee_benefit_expense", "<"),
    ("profit_before_tax", "profit_for_year", "<"),
    ("profit_for_year", "profit_attributable_to_owners", "<="),
    ("total_assets", "total_equity", "<"),
    ("total_assets", "cash_and_cash_equivalents", "<"),
]

# Figures the test questions quote: metric -> question number (Infosys revenue is INF-01, profit INF-02, ...).
QUESTION_FIGURES = {"revenue": "01", "profit_attributable_to_owners": "02"}

# Growth rates printed in the reports' narrative pages (and quoted in the test questions).
REPORTED_GROWTH = [
    ("Infosys", "revenue", 6.1, "INF-05"),
    ("TCS", "profit_attributable_to_owners", 5.8, "TCS-05"),
    ("Wipro", "revenue", -0.75, "WIP-05"),
    ("HCLTech", "profit_attributable_to_owners", 10.8, "HCL-05"),
]


@dataclass
class CheckResult:
    check: str
    company: str
    passed: bool
    detail: str


def _index(figures: list[Figure]) -> dict[tuple[str, str, str], Figure]:
    return {(f.company, f.fiscal_year, f.metric): f for f in figures}


def _first_number(text: str) -> float | None:
    m = re.search(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+|\d+", text)
    return float(m.group().replace(",", "")) if m else None


def check_complete(figures: list[Figure], companies: list[str], years: list[str]) -> list[CheckResult]:
    have = _index(figures)
    results = []
    for company in companies:
        missing = [f"{m} {y}" for m in METRICS for y in years if (company, y, m) not in have]
        results.append(CheckResult("complete", company, not missing,
                                   "all metrics, both years" if not missing else "missing: " + ", ".join(missing)))
    return results


def check_relations(figures: list[Figure]) -> list[CheckResult]:
    have = _index(figures)
    results = []
    for company, year in sorted({(f.company, f.fiscal_year) for f in figures}):
        broken = []
        for big, small, op in RELATIONS:
            a, b = have.get((company, year, big)), have.get((company, year, small))
            if a is None or b is None:
                continue
            ok = b.value < a.value if op == "<" else b.value <= a.value
            if not ok:
                broken.append(f"{small} ({b.value:,.0f}) should be {op} {big} ({a.value:,.0f})")
        eps = have.get((company, year, "eps_basic"))
        if eps is not None and eps.value <= 0:
            broken.append(f"eps_basic should be positive, got {eps.value}")
        results.append(CheckResult(f"consistent {year}", company, not broken,
                                   "all relations hold" if not broken else "; ".join(broken)))
    return results


def check_against_questions(figures: list[Figure], questions: list[EvalQuestion], fiscal_year: str) -> list[CheckResult]:
    have = _index(figures)
    by_id = {q.id: q for q in questions}
    prefixes = {q.company: q.id.split("-")[0] for q in questions}
    results = []
    for company, prefix in sorted(prefixes.items()):
        for metric, number in QUESTION_FIGURES.items():
            q = by_id.get(f"{prefix}-{number}")
            fig = have.get((company, fiscal_year, metric))
            if q is None or fig is None:
                continue
            quoted = _first_number(q.expected_answer)
            ok = quoted is not None and abs(quoted - fig.reported_value) < 0.5
            results.append(CheckResult(f"matches {q.id}", company, ok,
                                       f"{metric}: statement {fig.reported_value:,.0f}, question answer {quoted:,.0f}"))
    for company, metric, pct, qid in REPORTED_GROWTH:
        now = have.get((company, fiscal_year, metric))
        before = [f for f in _index(figures).values()
                  if f.company == company and f.metric == metric and f.fiscal_year < fiscal_year]
        if now is None or not before:
            continue
        prev = max(before, key=lambda f: f.fiscal_year)
        growth = (now.value / prev.value - 1) * 100
        ok = abs(growth - pct) <= 0.05 + 1e-9 or round(growth, 1) == round(pct, 1)
        results.append(CheckResult(f"growth matches {qid}", company, ok,
                                   f"{metric} growth from statements {growth:.2f}%, report text {pct}%"))
    return results
