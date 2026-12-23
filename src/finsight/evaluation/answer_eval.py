"""Score the agent's final answers on the test questions.

For each question:
- abstention: unanswerable questions should get "not found"; answerable ones should not.
- number match (figure and comparison questions): the answer contains the expected key number, the first number
  in expected_answer. Rounding and ₹ million -> ₹ crore conversion are accepted, and growth rates match within 0.1 points.
- citation page: at least one cited source is from the right company and one of the expected pages.

Text questions have no automatic correctness check beyond the citation page; read their answers.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from finsight.agent.checks import numbers_in
from finsight.evaluation.questions import EvalQuestion

_FIRST_NUMBER = re.compile(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?")


@dataclass
class AnswerScore:
    id: str
    company: str
    type: str
    status: str
    abstention_correct: bool
    number_match: bool | None
    citation_page_hit: bool | None
    cited_pages: list[int]
    tool_calls: int
    llm_calls: int
    seconds: float
    answer: str


def expected_key_number(q: EvalQuestion) -> tuple[float, bool] | None:
    """(number, is_percent) from the start of the expected answer, or None."""
    m = _FIRST_NUMBER.search(q.expected_answer)
    if not m:
        return None
    rest = q.expected_answer[m.end(): m.end() + 2]
    return float(m.group().replace(",", "")), rest.startswith("%")


def number_match(q: EvalQuestion, answer: str) -> bool | None:
    if q.type not in ("figure", "comparison"):
        return None
    key = expected_key_number(q)
    if key is None:
        return None
    value, is_percent = key
    found = numbers_in(answer)
    if is_percent:
        return any(abs(abs(x) - abs(value)) <= 0.1 for x in found)
    targets = [value] + ([round(value / 10, 1)] if "million" in q.expected_answer else [])
    return any(abs(x - t) <= max(0.5, t * 0.0005) for x in found for t in targets)


def score_answer(q: EvalQuestion, result) -> AnswerScore:
    """result: agent.graph.AgentResult (or a dict with the same keys)."""
    r = result if isinstance(result, dict) else result.to_dict()
    abstained = r["status"] == "not_found"
    cited_pages = [c["pdf_page"] for c in r["citations"] if c["company"] == q.company]
    page_hit = None
    if q.answerable:
        page_hit = any(p in q.expected_pages for p in cited_pages)
    return AnswerScore(
        id=q.id, company=q.company, type=q.type, status=r["status"],
        abstention_correct=abstained == (not q.answerable),
        number_match=number_match(q, r["answer"]) if q.answerable else None,
        citation_page_hit=page_hit, cited_pages=sorted(set(cited_pages)),
        tool_calls=r["tool_calls"], llm_calls=r["llm_calls"], seconds=r["seconds"], answer=r["answer"],
    )


def summarize_answers(scores: list[AnswerScore]) -> dict:
    def rate(values):
        values = [v for v in values if v is not None]
        return {"n": len(values), "rate": round(sum(values) / len(values), 3) if values else None}

    answerable = [s for s in scores if s.type != "unanswerable"]
    unanswerable = [s for s in scores if s.type == "unanswerable"]
    out = {
        "questions": len(scores),
        "number_match": rate([s.number_match for s in answerable]),
        "citation_page_hit": rate([s.citation_page_hit for s in answerable]),
        "false_not_found": sum(s.status == "not_found" for s in answerable),
        "correct_not_found": rate([s.abstention_correct for s in unanswerable]),
        "unverified": sum(s.status == "unverified" for s in scores),
        "errors": sum(s.status == "error" for s in scores),
        "avg_tool_calls": round(sum(s.tool_calls for s in scores) / len(scores), 2) if scores else None,
        "avg_llm_calls": round(sum(s.llm_calls for s in scores) / len(scores), 2) if scores else None,
        "avg_seconds": round(sum(s.seconds for s in scores) / len(scores), 1) if scores else None,
        "by_type": {},
    }
    for t in sorted({s.type for s in scores}):
        group = [s for s in scores if s.type == t]
        out["by_type"][t] = {"n": len(group), "number_match": rate([s.number_match for s in group])["rate"],
                             "citation_page_hit": rate([s.citation_page_hit for s in group])["rate"],
                             "abstention_correct": rate([s.abstention_correct for s in group])["rate"]}
    return out


def save_answer_results(out_dir: Path, run_name: str, summary: dict, scores: list[AnswerScore],
                        results: list, info: dict) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"run": run_name, "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "info": info, "summary": summary, "scores": [asdict(s) for s in scores],
               "results": [r if isinstance(r, dict) else r.to_dict() for r in results]}
    json_path = out_dir / f"{run_name}.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    csv_path = out_dir / f"{run_name}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "status", "number_match", "citation_page_hit", "abstention_correct",
                    "tool_calls", "seconds", "answer"])
        for s in scores:
            w.writerow([s.id, s.type, s.status, s.number_match, s.citation_page_hit, s.abstention_correct,
                        s.tool_calls, s.seconds, s.answer])
    return {"json": json_path, "csv": csv_path}
