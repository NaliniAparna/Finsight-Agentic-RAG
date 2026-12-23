"""Look of the web app: CSS, the header banner and small HTML pieces (cards, badges).

All text that comes from the API is escaped before it goes into HTML, so a passage or an answer
can never inject markup into the page.
"""

from __future__ import annotations

import base64
import html
import re
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stMarkdown, .stTextInput, .stSelectbox, button { font-family: 'Inter', sans-serif; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1280px; }
#MainMenu, footer { visibility: hidden; }

/* header banner */
.fs-hero { display: flex; align-items: center; justify-content: space-between; gap: 24px;
  background: linear-gradient(120deg, #0B1F4D 0%, #1D4ED8 58%, #0D9488 100%);
  border-radius: 20px; padding: 26px 32px; color: #fff; margin-bottom: 18px;
  box-shadow: 0 12px 32px rgba(15, 23, 42, 0.18); }
.fs-hero h1 { color: #fff; font-size: 2.1rem; font-weight: 800; margin: 0; padding: 0; letter-spacing: -0.02em; }
.fs-hero p { color: #DBEAFE; font-size: 1.02rem; margin: 6px 0 14px 0; max-width: 640px; }
.fs-brand { display: flex; align-items: center; gap: 14px; }
.fs-brand img { width: 52px; height: 52px; }
.fs-pill { display: inline-block; background: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.25);
  color: #fff; border-radius: 999px; padding: 4px 12px; margin: 4px 6px 0 0; font-size: 0.82rem; font-weight: 500; }
.fs-hero-art img { width: 300px; max-width: 100%; }
@media (max-width: 900px) { .fs-hero-art { display: none; } }

/* KPI cards */
.fs-kpi { background: #fff; border: 1px solid #E2E8F0; border-radius: 16px; padding: 16px 18px;
  box-shadow: 0 1px 3px rgba(15,23,42,0.06); border-top: 4px solid var(--accent); height: 100%; }
.fs-kpi .name { display: flex; align-items: center; gap: 8px; font-weight: 700; color: #0F172A; font-size: 0.95rem; }
.fs-kpi .badge { width: 28px; height: 28px; border-radius: 8px; background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center; font-size: 0.72rem; font-weight: 800; }
.fs-kpi .label { color: #64748B; font-size: 0.78rem; margin-top: 10px; text-transform: uppercase; letter-spacing: 0.04em; }
.fs-kpi .value { font-size: 1.45rem; font-weight: 800; color: #0F172A; margin-top: 2px; }
.fs-kpi .delta { font-size: 0.85rem; font-weight: 600; margin-top: 2px; }
.fs-kpi .src { color: #94A3B8; font-size: 0.75rem; margin-top: 6px; }
.up { color: #15803D; } .down { color: #B91C1C; }

/* badges and chips */
.fs-status { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 4px 12px;
  font-size: 0.82rem; font-weight: 700; }
.fs-status.answered { background: #DCFCE7; color: #166534; }
.fs-status.not_found { background: #E0F2FE; color: #075985; }
.fs-status.unverified { background: #FEF3C7; color: #92400E; }
.fs-status.error { background: #FEE2E2; color: #991B1B; }
.fs-chip { display: inline-block; background: #F1F5F9; color: #475569; border-radius: 8px; padding: 3px 9px;
  margin: 0 6px 6px 0; font-size: 0.78rem; font-weight: 500; }
.fs-tag { display: inline-block; border-radius: 6px; padding: 2px 8px; font-size: 0.75rem; font-weight: 700; color: #fff; }

/* question heading and source cards */
.fs-question { font-size: 1.15rem; font-weight: 700; color: #0F172A; margin: 6px 0 10px 0; }
.fs-source { background: #fff; border: 1px solid #E2E8F0; border-left: 4px solid var(--accent); border-radius: 12px;
  padding: 10px 14px; margin-bottom: 10px; }
.fs-source .head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 0.82rem; color: #334155; font-weight: 600; }
.fs-source .body { font-size: 0.84rem; color: #475569; margin-top: 6px; line-height: 1.45; }
.fs-source mark { background: #FEF08A; padding: 0 2px; border-radius: 3px; }

/* sidebar */
section[data-testid="stSidebar"] { background: #0F172A; }
section[data-testid="stSidebar"] * { color: #E2E8F0; }
section[data-testid="stSidebar"] .stButton button { background: #1E293B; border: 1px solid #334155; color: #E2E8F0;
  text-align: left; justify-content: flex-start; border-radius: 10px; font-size: 0.85rem; }
section[data-testid="stSidebar"] .stButton button > div,
section[data-testid="stSidebar"] .stButton button > div > span,
section[data-testid="stSidebar"] .stButton button [data-testid="stMarkdownContainer"] { justify-content: flex-start; width: 100%; text-align: left; }
section[data-testid="stSidebar"] .stButton button p { text-align: left; }
section[data-testid="stSidebar"] .stButton button:hover { border-color: #60A5FA; color: #fff; }
.fs-side-brand { display: flex; align-items: center; gap: 10px; font-size: 1.25rem; font-weight: 800; margin-bottom: 4px; }
.fs-side-brand img { width: 34px; height: 34px; }
.fs-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }
.fs-side-card { background: #1E293B; border: 1px solid #334155; border-radius: 12px; padding: 10px 12px; font-size: 0.85rem; margin: 10px 0; }

/* view switcher */
div[data-testid="stButtonGroup"] button { border-radius: 10px; padding: 6px 16px; font-weight: 600; }
/* tabs */
.stTabs [data-baseweb="tab-list"] { gap: 6px; }
.stTabs [data-baseweb="tab"] { background: #EEF2F7; border-radius: 10px 10px 0 0; padding: 8px 16px; font-weight: 600; }
.stTabs [aria-selected="true"] { background: #fff; }
div[data-testid="stExpander"] details { border-radius: 12px; border-color: #E2E8F0; background: #fff; }
</style>
"""


@lru_cache(maxsize=None)
def asset_uri(name: str) -> str:
    """An SVG from the assets folder as a data URI, for use in <img src=...>."""
    data = (ASSETS / name).read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(data).decode()


def esc(text) -> str:
    return html.escape(str(text))


def hero(records: int | None, model: str | None, figures: int = 88) -> str:
    pills = ["4 companies · FY 2024-25", f"{records:,} report passages" if records else "index loading",
             f"{figures} statement figures", "every answer cites its page"]
    if model:
        pills.append(f"model: {model}")
    return (
        '<div class="fs-hero"><div>'
        f'<div class="fs-brand"><img src="{asset_uri("logo.svg")}" alt=""><h1>FinSight AI</h1></div>'
        "<p>Ask questions about the annual reports of Infosys, TCS, Wipro and HCLTech. Answers come from the "
        "reports and the financial statements, with the page for every figure.</p>"
        + "".join(f'<span class="fs-pill">{esc(p)}</span>' for p in pills)
        + f'</div><div class="fs-hero-art"><img src="{asset_uri("hero.svg")}" alt=""></div></div>'
    )


def kpi_card(company: str, color: str, initials: str, value: str, delta: str | None, up: bool | None, source: str) -> str:
    delta_html = ""
    if delta:
        cls = "up" if up else "down"
        arrow = "▲" if up else "▼"
        delta_html = f'<div class="delta {cls}">{arrow} {esc(delta)} vs FY 2023-24</div>'
    return (
        f'<div class="fs-kpi" style="--accent:{color}">'
        f'<div class="name"><span class="badge">{esc(initials)}</span>{esc(company)}</div>'
        f'<div class="label">Revenue FY 2024-25</div><div class="value">{esc(value)}</div>{delta_html}'
        f'<div class="src">{esc(source)}</div></div>'
    )


def status_badge(status: str, text: str) -> str:
    icon = {"answered": "✓", "not_found": "ⓘ", "unverified": "!", "error": "✕"}.get(status, "•")
    return f'<span class="fs-status {esc(status)}">{icon} {esc(text)}</span>'


def chips(items: list[str]) -> str:
    return "".join(f'<span class="fs-chip">{esc(i)}</span>' for i in items)


def highlight(text: str, query: str | None) -> str:
    """Escape the text and mark the query's words (3 letters or more)."""
    safe = esc(text)
    words = sorted({w for w in re.findall(r"[A-Za-z0-9]{3,}", query or "")}, key=len, reverse=True)
    if not words:
        return safe
    pattern = re.compile("(" + "|".join(re.escape(w) for w in words) + ")", re.IGNORECASE)
    return pattern.sub(r"<mark>\1</mark>", safe)


def source_card(tag: str, company: str, color: str, page: str, kind: str, text: str, query: str | None = None,
                limit: int = 420) -> str:
    shown = text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."
    return (
        f'<div class="fs-source" style="--accent:{color}"><div class="head">'
        f'<span class="fs-tag" style="background:{color}">{esc(tag)}</span>{esc(company)} · {esc(page)}'
        + (f'<span class="fs-chip" style="margin:0">{esc(kind)}</span>' if kind else "")
        + f'</div><div class="body">{highlight(shown, query)}</div></div>'
    )
