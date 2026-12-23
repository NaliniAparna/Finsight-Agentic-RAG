"""Check a draft answer before it is shown.

1. Citations: an answer (other than "not found") must cite at least one source ID, and every
   cited ID must be one the tools actually returned for this question.
2. Numbers: every number in the answer must come from a tool result (a statement figure, a passage,
   or a calculate result). Rounding is allowed, and so are crore/million conversions (x10, /10).
   Years, fiscal-year labels, the day in dates and small counts below 10 are not checked.
   Citations may be single ([S1]) or grouped ([S1, S2]).

A failed check sends the answer back to the model once with the problems listed; if it fails again,
the answer is shown marked as unverified.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

NOT_FOUND = "I could not find this in the annual reports."

_CITATION_GROUP = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")    # [S1] or [S1, S2, S3]
_SOURCE_ID = re.compile(r"S\d+")
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
_DATE_DAY = re.compile(rf"\b{_MONTHS}\s+\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS}", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")
_FY_LABEL = re.compile(r"\b(?:FY\s?)?(?:19|20)\d{2}\s?[-–]\s?\d{2,4}\b|\bFY\s?\d{2,4}\b|\b(?:19|20)\d{2}\b", re.I)


@dataclass
class CheckResult:
    passed: bool
    not_found: bool
    problems: list[str] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)


def is_not_found(answer: str) -> bool:
    return answer.strip().lower().startswith(NOT_FOUND[:30].lower())


def cited_ids(text: str) -> list[str]:
    """Source IDs in citation brackets, in order of first use: '[S1, S2] ... [S4]' -> ['S1', 'S2', 'S4']."""
    ids = [i for group in _CITATION_GROUP.findall(text) for i in _SOURCE_ID.findall(group)]
    return list(dict.fromkeys(ids))


def numbers_in(text: str) -> list[float]:
    """Numbers in a text, leaving out citations, years, fiscal-year labels and the day in dates ("March 31")."""
    text = _CITATION_GROUP.sub(" ", text)
    text = _DATE_DAY.sub(" ", text)
    text = _FY_LABEL.sub(" ", text)
    return [float(m.replace(",", "")) for m in _NUMBER.findall(text)]


def _grounded(value: float, known: set[float]) -> bool:
    if value < 10:
        return True
    for k in known:
        for candidate in (k, k / 10, k * 10, k / 100, k * 100):
            if abs(value - candidate) <= max(0.051, abs(candidate) * 0.0005):
                return True
            if abs(value - round(candidate)) < 1e-9 or abs(value - round(candidate, 1)) < 1e-9:
                return True
    return False


def check_answer(answer: str, sources: dict, tool_outputs: list[dict]) -> CheckResult:
    """sources: id -> Source; tool_outputs: every tool result for this question (as returned to the model)."""
    if is_not_found(answer):
        return CheckResult(passed=True, not_found=True)
    problems = []
    cited = cited_ids(answer)
    if not cited:
        problems.append("The answer cites no source. Add [S#] after each fact.")
    unknown = [c for c in cited if c not in sources]
    if unknown:
        problems.append(f"These source IDs were never returned by a tool: {', '.join(unknown)}.")

    known = set(numbers_in(json.dumps(tool_outputs, ensure_ascii=False)))
    ungrounded = sorted({v for v in numbers_in(answer) if not _grounded(v, known)})
    if ungrounded:
        shown = ", ".join(f"{v:g}" for v in ungrounded[:6])
        problems.append(f"These numbers are not in any tool result: {shown}. Use only tool numbers, and calculate for arithmetic.")
    return CheckResult(passed=not problems, not_found=False, problems=problems, cited=cited)
