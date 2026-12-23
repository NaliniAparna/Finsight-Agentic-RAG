"""The test question set: load it and check that it is well formed.

Each line of eval/questions.jsonl is one question with its expected answer and the PDF
pages where that answer appears. The checks here catch typing mistakes in the file
(a duplicate ID, a page written as text, a misspelled company) before any scoring runs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

QUESTION_TYPES = ("figure", "comparison", "text", "unanswerable")
REQUIRED_FIELDS = ("id", "company", "fiscal_year", "type", "question", "expected_answer", "expected_pages")


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    company: str
    fiscal_year: str
    type: str
    question: str
    expected_answer: str
    expected_pages: tuple[int, ...]
    notes: str = ""
    reviewed: bool = False

    @property
    def answerable(self) -> bool:
        return self.type != "unanswerable"


def load_questions(path: Path, companies: set[str] | None = None) -> list[EvalQuestion]:
    """Read the question file. Raises ValueError naming the line of the first problem found.

    companies: if given, every question must name one of these companies.
    """
    questions: list[EvalQuestion] = []
    seen: set[str] = set()
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            if not line.strip():
                continue
            where = f"{Path(path).name} line {line_no}"
            try:
                item = json.loads(line)
            except json.JSONDecodeError as err:
                raise ValueError(f"{where}: not valid JSON ({err.msg})") from None

            missing = [k for k in REQUIRED_FIELDS if k not in item]
            if missing:
                raise ValueError(f"{where}: missing {', '.join(missing)}")
            qid = item["id"]
            if qid in seen:
                raise ValueError(f"{where}: duplicate id {qid}")
            seen.add(qid)
            if item["type"] not in QUESTION_TYPES:
                raise ValueError(f"{where}: type must be one of {QUESTION_TYPES}, got {item['type']!r}")
            if companies is not None and item["company"] not in companies:
                raise ValueError(f"{where}: unknown company {item['company']!r}")

            pages = item["expected_pages"]
            if not isinstance(pages, list) or not all(isinstance(p, int) and p > 0 for p in pages):
                raise ValueError(f"{where}: expected_pages must be a list of page numbers (whole numbers above 0)")
            if item["type"] == "unanswerable" and pages:
                raise ValueError(f"{where}: an unanswerable question has no expected pages")
            if item["type"] != "unanswerable" and not pages:
                raise ValueError(f"{where}: an answerable question needs at least one expected page")

            questions.append(EvalQuestion(
                id=qid,
                company=item["company"],
                fiscal_year=item["fiscal_year"],
                type=item["type"],
                question=item["question"],
                expected_answer=item["expected_answer"],
                expected_pages=tuple(sorted(set(pages))),
                notes=item.get("notes", "") or "",
                reviewed=bool(item.get("reviewed", False)),
            ))
    if not questions:
        raise ValueError(f"{Path(path).name}: no questions found")
    return questions
