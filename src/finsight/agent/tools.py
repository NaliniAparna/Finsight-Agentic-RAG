"""The four tools the agent can call, and their descriptions for the model.

| Tool | Answers |
|---|---|
| search_reports | anything written in the reports (strategy, risks, employees, dividends, ...) |
| get_financial_figure | one statement figure for one company (from the SQLite table, Stage 3) |
| compare_companies | one statement figure for all companies, ranked |
| calculate | arithmetic, so the model never does sums in its head |

Every piece of evidence a tool returns gets an ID (S1, S2, ...). The agent must cite those IDs,
and the citation check (agent/checks.py) verifies them.
"""

from __future__ import annotations

import ast
import operator
from dataclasses import dataclass, field
from pathlib import Path

from finsight.financials.extract import METRICS
from finsight.financials.store import query_financials


@dataclass
class Source:
    id: str
    kind: str                     # "report text" or "financial statement"
    company: str
    fiscal_year: str
    pdf_page: int
    printed_page: int | None
    text: str


# ---- calculator ---------------------------------------------------------------------------

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def calculate(expression: str) -> float:
    """Evaluate + - * / ** and brackets on numbers. Nothing else is allowed (no names, no function calls)."""
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            if isinstance(node.op, ast.Pow) and abs(ev(node.right)) > 10:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        raise ValueError("only numbers, + - * / ** and brackets are allowed")
    if len(expression) > 200:
        raise ValueError("expression too long")
    return float(ev(ast.parse(expression.replace(",", ""), mode="eval")))


# ---- tool descriptions for the model ------------------------------------------------------

def tool_declarations(companies: list[str]) -> list[dict]:
    """JSON-schema style descriptions; agent/llm.py turns them into the provider's format."""
    metric_list = ", ".join(f"{m} ({desc})" for m, (desc, _) in METRICS.items())
    return [
        {"name": "search_reports",
         "description": ("Search the annual report text. Use for anything that is not a statement figure: strategy, "
                         "AI platforms, risks, employees, dividends, margins as stated, segment details. "
                         "Returns passages with source IDs."),
         "parameters": {"type": "object", "properties": {
             "query": {"type": "string", "description": "What to look for, in plain words"},
             "company": {"type": "string", "enum": companies, "description": "Search only this company's report"}},
             "required": ["query"]}},
        {"name": "get_financial_figure",
         "description": ("Get a figure from a company's consolidated financial statements (amounts in ₹ crore, EPS in ₹). "
                         f"Metrics: {metric_list}. Fiscal years: 2024-25 and 2023-24."),
         "parameters": {"type": "object", "properties": {
             "company": {"type": "string", "enum": companies},
             "metric": {"type": "string", "enum": list(METRICS)},
             "fiscal_year": {"type": "string", "enum": ["2024-25", "2023-24"],
                             "description": "Leave out to get both years"}},
             "required": ["company", "metric"]}},
        {"name": "compare_companies",
         "description": "Get one statement metric for every company in one fiscal year, largest first.",
         "parameters": {"type": "object", "properties": {
             "metric": {"type": "string", "enum": list(METRICS)},
             "fiscal_year": {"type": "string", "enum": ["2024-25", "2023-24"]}},
             "required": ["metric"]}},
        {"name": "calculate",
         "description": ("Do arithmetic exactly, for example growth: (48553 - 45908) / 45908 * 100. "
                         "Numbers, + - * / ** and brackets only."),
         "parameters": {"type": "object", "properties": {
             "expression": {"type": "string"}}, "required": ["expression"]}},
    ]


# ---- running the tools --------------------------------------------------------------------

@dataclass
class ToolBox:
    """Runs tool calls and keeps every source returned during one question."""
    searcher: object                 # retrieval.searcher.ReportSearcher (or a stand-in in tests)
    db_path: Path
    search_results: int = 5
    source_chars: int = 1200
    sources: dict[str, Source] = field(default_factory=dict)

    def _add(self, **kw) -> Source:
        src = Source(id=f"S{len(self.sources) + 1}", **kw)
        self.sources[src.id] = src
        return src

    def run(self, name: str, args: dict) -> dict:
        """Run one tool. Errors are returned to the model as {"error": ...} so it can correct itself."""
        # The model may send a field as null (for example "company": null); treat that as not given.
        args = {k: v for k, v in (args or {}).items() if v is not None}
        try:
            if name == "search_reports":
                return self._search(args.get("query", ""), args.get("company"))
            if name == "get_financial_figure":
                rows = query_financials(self.db_path, args.get("company", ""), args.get("metric", ""), args.get("fiscal_year"))
                return {"figures": [self._figure(r) for r in rows]}
            if name == "compare_companies":
                return self._compare(args.get("metric", ""), args.get("fiscal_year", "2024-25"))
            if name == "calculate":
                return {"expression": args.get("expression", ""), "result": round(calculate(args.get("expression", "")), 4)}
            return {"error": f"Unknown tool {name!r}"}
        except (ValueError, TypeError, FileNotFoundError, SyntaxError, ZeroDivisionError) as err:
            return {"error": str(err)}

    def _search(self, query: str, company: str | None) -> dict:
        if not query.strip():
            return {"error": "query is empty"}
        results = []
        for chunk, _score in self.searcher.search(query, company=company, k=self.search_results):
            src = self._add(kind="report text", company=chunk.company, fiscal_year=chunk.fiscal_year,
                            pdf_page=chunk.pdf_page, printed_page=chunk.printed_page,
                            text=" ".join(chunk.text.split())[: self.source_chars])
            results.append({"source_id": src.id, "company": src.company, "pdf_page": src.pdf_page, "text": src.text})
        return {"results": results} if results else {"results": [], "note": "nothing found"}

    def _figure(self, row: dict) -> dict:
        src = self._add(kind="financial statement", company=row["company"], fiscal_year=row["fiscal_year"],
                        pdf_page=row["pdf_page"], printed_page=row["printed_page"],
                        text=f"{row['statement']}: {row['source_text']}")
        return {"source_id": src.id, "company": row["company"], "fiscal_year": row["fiscal_year"],
                "metric": row["metric"], "value": row["value"], "unit": row["unit"],
                "as_printed": f"{row['reported_value']:,.2f} {row['reported_unit']}"}

    def _compare(self, metric: str, fiscal_year: str) -> dict:
        rows = []
        for company in self.searcher.companies:
            rows += query_financials(self.db_path, company, metric, fiscal_year)
        rows.sort(key=lambda r: -r["value"])
        return {"metric": metric, "fiscal_year": fiscal_year, "ranking": [self._figure(r) for r in rows]}
