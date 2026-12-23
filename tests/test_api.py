"""Tests for the API and the web app (Stage 6). Fake services stand in for the models and Gemini."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from finsight.agent.graph import AgentResult
from finsight.api.main import create_app
from finsight.api.services import Services
from finsight.financials.extract import Figure
from finsight.financials.store import write_database
from finsight.retrieval.keyword import ChunkRecord
from finsight.ui.client import ApiClient
from finsight.ui.format import citation_title, inr, status_label, step_line

APP = Path(__file__).resolve().parents[1] / "src" / "finsight" / "ui" / "streamlit_app.py"


class FakeSearcher:
    companies = ["Infosys", "TCS"]

    def search(self, query, company=None, k=5):
        if company not in (None, *self.companies):
            raise ValueError(f"Unknown company {company!r}")
        return [(ChunkRecord("tcs_p13_c0", "TCS", "2024-25", 13, 11, "TCS has 607,979 employees."), 0.91)][:k]


class FakeAgent:
    def ask(self, question):
        if "crash" in question:
            raise RuntimeError("secret internal detail")
        return AgentResult(question, "TCS had 607,979 employees [S1].", "answered",
                           citations=[{"id": "S1", "kind": "report text", "company": "TCS", "fiscal_year": "2024-25",
                                       "pdf_page": 13, "printed_page": 11, "text": "TCS has 607,979 employees."}],
                           steps=[{"tool": "search_reports", "args": {"query": "employees"}, "result": "passages: S1 TCS p13"}],
                           tool_calls=1, llm_calls=2, seconds=1.2, model="fake-model")


@pytest.fixture
def services(tmp_path):
    fig = Figure("TCS", "2024-25", "revenue", 255324.0, "₹ crore", 255324.0, "₹ crore", "Statement of Profit and Loss",
                 "Consolidated, Ind AS", 181, 179, "Revenue from operations | 2,55,324 | 2,40,893")
    db = write_database([fig], tmp_path / "financials.db")
    return Services(None, FakeSearcher(), db, ["Infosys", "TCS"], 7093, agent=FakeAgent(), model="fake-model")


@pytest.fixture
def client(services):
    with TestClient(create_app(services), raise_server_exceptions=False) as c:
        yield c


def test_health_and_lists(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["records"] == 7093 and h["agent_ready"] and h["model"] == "fake-model"
    assert client.get("/companies").json() == ["Infosys", "TCS"]
    assert any(m["metric"] == "revenue" for m in client.get("/metrics").json())


def test_ask(client):
    r = client.post("/ask", json={"question": "  How many employees does TCS have?  "})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered" and body["question"] == "How many employees does TCS have?"
    assert body["citations"][0]["pdf_page"] == 13 and body["steps"][0]["tool"] == "search_reports"


def test_ask_validation_and_agent_missing(client, services):
    assert client.post("/ask", json={"question": "hi"}).status_code == 422
    assert client.post("/ask", json={"question": "x" * 501}).status_code == 422
    services.agent, services.agent_error = None, "No Gemini API key"
    r = client.post("/ask", json={"question": "How many employees?"})
    assert r.status_code == 503 and "No Gemini API key" in r.json()["detail"]


def test_unexpected_error_hides_details(client):
    r = client.post("/ask", json={"question": "please crash now"})
    assert r.status_code == 500
    assert "Internal error (id " in r.json()["detail"] and "secret" not in r.text


def test_search_and_figures(client):
    hits = client.get("/search", params={"q": "employees", "company": "TCS"}).json()
    assert hits[0]["pdf_page"] == 13 and hits[0]["score"] == 0.91
    assert client.get("/search", params={"q": "x"}).status_code == 422          # too short
    assert client.get("/search", params={"q": "employees", "company": "Acme"}).status_code == 400
    figs = client.get("/figures", params={"company": "tcs", "metric": "revenue"}).json()
    assert figs[0]["value"] == 255324.0 and figs[0]["pdf_page"] == 181
    bad = client.get("/figures", params={"company": "TCS", "metric": "sales"})
    assert bad.status_code == 400 and "Known metrics" in bad.json()["detail"]


# ---- the web app's helpers ------------------------------------------------------------------

def test_format_helpers():
    assert inr(255324.0, "₹ crore") == "₹2,55,324 crore"
    assert inr(89088.4, "₹ crore") == "₹89,088.4 crore"
    assert inr(-1272.0, "₹ crore") == "-₹1,272 crore"
    assert inr(134.19, "₹ per share") == "₹134.19 per share"
    assert status_label("unverified")[1] == "warning" and status_label("answered")[1] == "success"
    c = {"id": "S1", "company": "TCS", "fiscal_year": "2024-25", "pdf_page": 13, "printed_page": 11, "kind": "report text"}
    assert citation_title(c) == "[S1] TCS FY 2024-25, PDF page 13 (printed page 11), report text"
    assert step_line(1, {"tool": "calculate", "args": {"expression": "1+1"}, "result": "1+1 = 2"}) == \
        "1. calculate(expression='1+1') → 1+1 = 2"


def test_api_client_reports_errors_instead_of_raising(client, monkeypatch):
    unreachable = ApiClient("http://127.0.0.1:9")
    data, error = unreachable.health()
    assert data is None and "not reachable" in error

    import requests

    def via_test_client(method, url, timeout=None, **kw):       # route the client's calls into the TestClient
        return client.request(method, url.replace("http://api", ""), **kw)
    monkeypatch.setattr(requests, "request", via_test_client)
    api = ApiClient("http://api")
    assert api.health()[0]["records"] == 7093
    assert api.ask("How many employees does TCS have?")[0]["status"] == "answered"
    assert api.figures("TCS", "sales")[1].startswith("Unknown metric")
    assert "at least 3 characters" in api.ask("hi")[1]


@pytest.fixture
def fresh_streamlit_cache():
    """The app caches API answers; clear them so one test's fake API does not leak into the next."""
    import streamlit as st
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def test_streamlit_app_runs(client, monkeypatch, fresh_streamlit_cache):
    """The real Streamlit script, run headless, against the fake API."""
    from streamlit.testing.v1 import AppTest
    import requests

    monkeypatch.setattr(requests, "request",
                        lambda method, url, timeout=None, **kw: client.request(method, url.replace("http://api", ""), **kw))
    monkeypatch.setenv("FINSIGHT_API_URL", "http://api")
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception
    assert any("7,093" in m.value for m in at.sidebar.markdown)
    at.chat_input[0].set_value("How many employees does TCS have?").run()
    assert not at.exception
    page = " ".join(m.value for m in at.markdown)
    assert "Answered and checked" in page                       # status badge
    assert ">S1<" in page and "TCS FY 2024-25" in page          # source card
    assert any("Revenue FY 2024-25" in m.value for m in at.markdown)   # revenue cards


def test_streamlit_app_with_api_down(monkeypatch, fresh_streamlit_cache):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("FINSIGHT_API_URL", "http://127.0.0.1:9")
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception
    assert any("not reachable" in e.value for e in at.error)


def test_ui_format_helpers():
    from finsight.ui.format import company_color, growth_pct, initials, short_inr
    assert growth_pct(110, 100) == pytest.approx(10.0)
    assert growth_pct(90, 100) == pytest.approx(-10.0)
    assert growth_pct(5, 0) is None and growth_pct(None, 4) is None
    assert short_inr(255324, "₹ crore") == "₹2.55 lakh crore"
    assert short_inr(89088.4, "₹ crore") == "₹89,088 crore"
    assert short_inr(134.19, "₹ per share") == "₹134.19 per share"
    assert initials("TCS") == "TCS" and initials("HCLTech") == "HCL"
    assert company_color("Unknown").startswith("#")


def test_ui_html_is_escaped():
    from finsight.ui.style import highlight, source_card
    card = source_card("S1", "TCS", "#000", "PDF page 1", "passage", "<script>alert(1)</script> revenue grew")
    assert "<script>" not in card and "&lt;script&gt;" in card
    assert highlight("Revenue from operations", "revenue") == "<mark>Revenue</mark> from operations"


def test_sidebar_question_opens_ask_view(client, monkeypatch, fresh_streamlit_cache):
    """Reported in Colab: a sidebar question clicked on another tab showed nothing. It must open Ask and answer."""
    from streamlit.testing.v1 import AppTest
    import requests

    monkeypatch.setattr(requests, "request",
                        lambda method, url, timeout=None, **kw: client.request(method, url.replace("http://api", ""), **kw))
    monkeypatch.setenv("FINSIGHT_API_URL", "http://api")
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    at.session_state["view"] = "Figures"
    at.run()
    assert not at.exception
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert at.session_state["view"] == "Ask"
    assert "Answered and checked" in " ".join(m.value for m in at.markdown)
