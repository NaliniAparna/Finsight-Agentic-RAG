"""Formatting helpers for the Streamlit app (kept apart so they can be tested without a browser)."""

from __future__ import annotations

STATUS = {
    "answered": ("Answered and checked", "success"),
    "not_found": ("Not in the reports", "info"),
    "unverified": ("Answered, but the citation check failed: verify against the sources", "warning"),
    "error": ("The model could not answer", "error"),
}

EXAMPLE_QUESTIONS = [
    "How much did TCS's profit attributable to shareholders grow in FY 2024-25?",
    "Which company had the highest revenue in FY 2024-25?",
    "What is Infosys Topaz?",
    "What dividend per share did Wipro declare for FY 2024-25?",
    "What was HCLTech's share price on 1 October 2025?",
]


def status_label(status: str) -> tuple[str, str]:
    """(text, kind) where kind is the Streamlit message type: success, info, warning or error."""
    return STATUS.get(status, (status, "info"))


def page_label(citation: dict) -> str:
    printed = citation.get("printed_page")
    return f"PDF page {citation['pdf_page']}" + (f" (printed page {printed})" if printed else "")


def citation_title(citation: dict) -> str:
    return (f"[{citation['id']}] {citation['company']} FY {citation['fiscal_year']}, "
            f"{page_label(citation)}, {citation['kind']}")


def inr(value: float, unit: str) -> str:
    """'₹2,55,324 crore' in Indian digit grouping, or '₹134.19 per share'."""
    if "per share" in unit:
        return f"₹{value:,.2f} per share"
    whole, _, decimals = f"{value:.1f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    digits = whole.lstrip("-")
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    text = digits + (f".{decimals}" if decimals != "0" else "")
    return f"{sign}₹{text} crore"


def step_line(i: int, step: dict) -> str:
    args = ", ".join(f"{k}={v!r}" for k, v in step["args"].items())
    return f"{i}. {step['tool']}({args}) → {step['result']}"


# Colours used to tell the companies apart in cards and charts (the app's own palette, not company branding).
COMPANY_COLORS = {"Infosys": "#2563EB", "TCS": "#7C3AED", "Wipro": "#0D9488", "HCLTech": "#EA580C"}


def company_color(company: str) -> str:
    return COMPANY_COLORS.get(company, "#475569")


def initials(company: str) -> str:
    """Short badge text: 'TCS', 'INF', 'WIP', 'HCL'."""
    return company if len(company) <= 3 else company[:3].upper()


def growth_pct(new: float | None, old: float | None) -> float | None:
    """Percentage change from old to new, or None when it cannot be computed."""
    if new is None or old in (None, 0):
        return None
    return (new - old) / abs(old) * 100


def short_inr(value: float, unit: str) -> str:
    """Compact card value: '₹2.55 lakh crore', '₹89,088 crore' or '₹134.19 per share'."""
    if "per share" in unit:
        return f"₹{value:,.2f} per share"
    if abs(value) >= 100000:
        return f"₹{value / 100000:.2f} lakh crore"
    return inr(round(value), unit)
