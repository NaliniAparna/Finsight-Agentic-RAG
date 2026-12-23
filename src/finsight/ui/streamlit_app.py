"""FinSight AI web app.

Layout: a header banner, a row of revenue cards (one per company), then four tabs:
Ask (the agent, with its sources and steps), Figures (statement figures compared across companies and years),
Search (report passages), How it works (the pipeline and the measured results).

The app only talks to the API (finsight.api.main), so the model, the index and the API key stay on the server.
Run:  streamlit run src/finsight/ui/streamlit_app.py   (with the API running; FINSIGHT_API_URL to change its address)
"""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from finsight.ui import style
from finsight.ui.client import ApiClient
from finsight.ui.format import (EXAMPLE_QUESTIONS, company_color, growth_pct, initials, inr, page_label,
                                short_inr, status_label, step_line)

st.set_page_config(page_title="FinSight AI", page_icon=str(style.ASSETS / "logo.svg"), layout="wide",
                   initial_sidebar_state="expanded")
st.markdown(style.CSS, unsafe_allow_html=True)
api = ApiClient()
DEFAULT_COMPANIES = ["Infosys", "TCS", "Wipro", "HCLTech"]
YEARS = ["2024-25", "2023-24"]


# ---- data from the API (cached so switching tabs does not call it again) -----------------------
@st.cache_data(ttl=15, show_spinner=False)
def load_health():
    return api.health()


@st.cache_data(ttl=3600, show_spinner=False)
def load_metrics():
    return api.metrics()


@st.cache_data(ttl=600, show_spinner=False)
def load_figure(company: str, metric: str):
    """Both years of one figure for one company: {year: row}, plus an error message or None."""
    rows, err = api.figures(company, metric)
    return ({r["fiscal_year"]: r for r in rows or []}, err)


VIEWS = {"Ask": ":material/forum: Ask", "Figures": ":material/bar_chart: Figures",
         "Search": ":material/search: Search", "How it works": ":material/info: How it works"}
st.session_state.setdefault("view", "Ask")
st.session_state.setdefault("last_view", "Ask")


def ask_example(question: str) -> None:
    """Sidebar question clicked: remember it and show the Ask view, wherever the user was."""
    st.session_state["pending_question"] = question
    st.session_state["view"] = "Ask"


def keep_a_view_selected() -> None:
    """Clicking the selected view again would leave none selected; keep the previous one instead."""
    if st.session_state["view"] is None:
        st.session_state["view"] = st.session_state["last_view"]
    st.session_state["last_view"] = st.session_state["view"]


health, health_error = load_health()
companies = health["companies"] if health else DEFAULT_COMPANIES

# ---- sidebar -----------------------------------------------------------------------------------
with st.sidebar:
    st.markdown(f'<div class="fs-side-brand"><img src="{style.asset_uri("logo.svg")}" alt="">FinSight AI</div>',
                unsafe_allow_html=True)
    st.caption("AI analyst for company annual reports")
    if health_error:
        status = f'<span class="fs-dot" style="background:#EF4444"></span>API not reachable<br><small>{style.esc(health_error)}</small>'
    elif health["agent_ready"]:
        status = (f'<span class="fs-dot" style="background:#22C55E"></span>Online · {health["records"]:,} passages'
                  f'<br><small>Model: {style.esc(health["model"])}</small>')
    else:
        status = (f'<span class="fs-dot" style="background:#F59E0B"></span>Search and figures only'
                  f'<br><small>{style.esc(health["agent_error"])}</small>')
    st.markdown(f'<div class="fs-side-card">{status}</div>', unsafe_allow_html=True)
    st.markdown("**Try a question**")
    for q in EXAMPLE_QUESTIONS:
        st.button(q, width="stretch", on_click=ask_example, args=(q,))
    st.markdown('<div class="fs-side-card"><small>Answers are written by an AI model from the reports. '
                'Check important figures against the cited pages.</small></div>', unsafe_allow_html=True)

# ---- header and revenue cards ------------------------------------------------------------------
st.markdown(style.hero(health["records"] if health else None, health["model"] if health else None),
            unsafe_allow_html=True)

if health_error:
    st.error("The assistant is starting up or not reachable. On the public demo, startup takes about a minute after "
             f"the Space wakes up: wait a moment, then refresh the page. ({health_error})")
    if st.button("Refresh", icon=":material/refresh:"):
        st.cache_data.clear()
        st.rerun()
else:
    cols = st.columns(len(companies))
    for col, company in zip(cols, companies):
        rows, err = load_figure(company, "revenue")
        new, old = rows.get("2024-25"), rows.get("2023-24")
        if err or not new:
            col.markdown(style.kpi_card(company, company_color(company), initials(company), "not available",
                                        None, None, err or ""), unsafe_allow_html=True)
            continue
        change = growth_pct(new["value"], old["value"] if old else None)
        col.markdown(style.kpi_card(
            company, company_color(company), initials(company), short_inr(new["value"], new["unit"]),
            f"{abs(change):.1f}%" if change is not None else None, change is not None and change >= 0,
            f"Source: PDF page {new['pdf_page']}, {new['statement']}"), unsafe_allow_html=True)
    st.write("")

# A view switcher instead of st.tabs: tabs cannot be switched by code, so a question clicked in the sidebar
# while another tab was open gave no visible answer (reported by the user in Colab).
view = st.segmented_control("View", list(VIEWS), key="view", format_func=VIEWS.get,
                            label_visibility="collapsed", on_change=keep_a_view_selected) or "Ask"


# ---- Ask ---------------------------------------------------------------------------------------
def show_answer(question: str, result: dict | None, error: str | None) -> None:
    with st.container(border=True):
        st.markdown(f'<div class="fs-question">{style.esc(question)}</div>', unsafe_allow_html=True)
        if error:
            st.error(error)
            return
        text, _ = status_label(result["status"])
        meta = [f"{result['tool_calls']} tool calls", f"{result['llm_calls']} model calls",
                f"{result['seconds']} s", result["model"] or ""]
        st.markdown(style.status_badge(result["status"], text) + "&nbsp;&nbsp;" + style.chips([m for m in meta if m]),
                    unsafe_allow_html=True)
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(result["answer"])
            if result["steps"]:
                with st.expander("How the answer was found"):
                    for i, step in enumerate(result["steps"], 1):
                        st.text(step_line(i, step))
            if result["problems"]:
                with st.expander("Citation check problems"):
                    for p in result["problems"]:
                        st.write("- " + p)
        with right:
            st.markdown(f"**Sources ({len(result['citations'])})**")
            if not result["citations"]:
                st.caption("No sources cited.")
            for c in result["citations"]:
                st.markdown(style.source_card(c["id"], f"{c['company']} FY {c['fiscal_year']}",
                                              company_color(c["company"]), page_label(c), c["kind"], c["text"]),
                            unsafe_allow_html=True)


if view == "Ask":
    st.session_state.setdefault("history", [])
    question = st.chat_input("Ask about revenue, profit, growth, strategy, AI platforms, dividends...")
    question = question or st.session_state.pop("pending_question", None)
    if question:
        with st.status(f"Answering: {question}", expanded=False) as progress:
            st.write("Searching the reports, reading the statements and checking the answer. This usually takes a few "
                     "seconds; on a free Gemini key it can take up to a minute when the rate limit is reached.")
            result, error = api.ask(question)
            progress.update(label="Answer ready" if not error else "The question could not be answered",
                            state="complete" if not error else "error")
        st.session_state["history"].insert(0, (question, result, error))
    if not st.session_state["history"]:
        st.info("Type a question below, or pick one on the left. Every answer lists the report pages it used, "
                "and the app says so when the reports do not contain the answer.", icon=":material/lightbulb:")
    for q, result, error in st.session_state["history"]:
        show_answer(q, result, error)

# ---- Figures -----------------------------------------------------------------------------------
if view == "Figures":
    metrics, metrics_error = load_metrics()
    if metrics_error:
        st.error(metrics_error)
    else:
        labels = {m["metric"]: m["description"] for m in metrics}
        metric = st.selectbox("Figure", list(labels), format_func=lambda m: labels[m])
        records, problems = [], []
        for company in companies:
            rows, err = load_figure(company, metric)
            if err:
                problems.append(f"{company}: {err}")
            for year in YEARS:
                if year in rows:
                    records.append({"Company": company, "Year": f"FY {year}", "Value": rows[year]["value"],
                                    "unit": rows[year]["unit"], "row": rows[year]})
        for p in problems:
            st.warning(p)
        if records:
            df = pd.DataFrame(records)
            unit = df["unit"].iloc[0]
            order = (df[df["Year"] == "FY 2024-25"].sort_values("Value", ascending=False)["Company"].tolist()
                     or companies)
            base = alt.Chart(df).encode(
                x=alt.X("Company:N", sort=order, title=None, axis=alt.Axis(labelAngle=0, labelFontSize=13)),
                xOffset=alt.XOffset("Year:N", sort=["FY 2023-24", "FY 2024-25"]),
                y=alt.Y("Value:Q", title=unit, axis=alt.Axis(format=",.0f", grid=True)),
                color=alt.Color("Year:N", sort=["FY 2023-24", "FY 2024-25"],
                                scale=alt.Scale(range=["#93C5FD", "#1D4ED8"]), legend=alt.Legend(orient="top", title=None)),
                tooltip=["Company", "Year", alt.Tooltip("Value:Q", format=",.2f")])
            chart = (base.mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6, size=34)
                     + base.mark_text(dy=-8, fontSize=11).encode(
                         color=alt.value("#334155"),
                         text=alt.Text("Value:Q", format=",.2f" if "per share" in unit else ",.0f")))
            st.altair_chart(chart.properties(height=380, title=labels[metric]).configure_view(strokeWidth=0)
                            .configure_title(fontSize=16, anchor="start"), width="stretch")

            table = []
            for company in order:
                rows, _ = load_figure(company, metric)
                new, old = rows.get("2024-25"), rows.get("2023-24")
                change = growth_pct(new["value"] if new else None, old["value"] if old else None)
                table.append({
                    "Company": company,
                    "FY 2024-25": inr(new["value"], new["unit"]) if new else "",
                    "FY 2023-24": inr(old["value"], old["unit"]) if old else "",
                    "Change": f"{change:+.1f}%" if change is not None else "",
                    "As printed (FY 2024-25)": f"{new['reported_value']:,.2f} {new['reported_unit']}" if new else "",
                    "Source": f"{new['statement']}, {page_label(new)}" if new else "",
                })
            st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")
            st.caption("Consolidated statements (Ind AS). Amounts in ₹ crore; Wipro's ₹ million figures are converted.")

# ---- Search ------------------------------------------------------------------------------------
if view == "Search":
    col1, col2 = st.columns([3, 1])
    query = col1.text_input("Search the reports", placeholder="e.g. generative AI strategy, attrition, dividend")
    company = col2.selectbox("Company", ["All companies"] + companies)
    if query:
        hits, err = api.search(query, None if company == "All companies" else company)
        if err:
            st.error(err)
        elif not hits:
            st.info("No passages found.")
        else:
            st.caption(f"{len(hits)} passages, best match first (hybrid search with reranking)")
            for i, h in enumerate(hits, 1):
                st.markdown(style.source_card(f"#{i}", f"{h['company']} FY {h['fiscal_year']}",
                                              company_color(h["company"]), page_label(h), f"score {h['score']:.2f}",
                                              h["text"], query=query, limit=900), unsafe_allow_html=True)

# ---- How it works ------------------------------------------------------------------------------
if view == "How it works":
    st.markdown("#### From annual report to checked answer")
    st.image(str(style.ASSETS / "pipeline.svg"), width="stretch")
    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown("**Search quality** (28 test questions, Colab, December 2026)")
        st.dataframe(pd.DataFrame([
            {"Method": "Vector search (baseline)", "Recall@5": 0.79, "Recall@10": 0.92, "MRR": 0.57},
            {"Method": "BM25 keyword search", "Recall@5": 0.75, "Recall@10": 0.83, "MRR": 0.63},
            {"Method": "Hybrid (rank fusion)", "Recall@5": 0.79, "Recall@10": 0.92, "MRR": 0.62},
            {"Method": "Hybrid + reranker (used)", "Recall@5": 0.83, "Recall@10": 0.96, "MRR": 0.68},
        ]), hide_index=True, width="stretch")
    with c2:
        st.markdown("**Agent** (one run, before the latest fixes)")
        st.dataframe(pd.DataFrame([
            {"Measure": "Correct number (20 figure questions)", "Result": "15 of 20"},
            {"Measure": "Expected page cited (24 answerable)", "Result": "18 of 24"},
            {"Measure": "Said 'not found' when it should (4)", "Result": "4 of 4"},
            {"Measure": "Average time per question", "Result": "3.3 s"},
        ]), hide_index=True, width="stretch")
    st.caption("Scores are provisional until the test questions have had a second review.")
    st.markdown("**Built with** " + style.chips(["PyMuPDF", "Sentence Transformers", "ChromaDB", "BM25",
                                                 "Cross-encoder reranker", "SQLite", "LangGraph", "Gemini",
                                                 "FastAPI", "Streamlit", "Docker", "GitHub Actions"]),
                unsafe_allow_html=True)
