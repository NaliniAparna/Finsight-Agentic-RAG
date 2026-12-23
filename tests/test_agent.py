"""Tests for the agent (Stage 5): tools, the citation check, the graph's routes, and answer scoring.
A scripted fake model stands in for Gemini, so no API key or network is needed."""

from pathlib import Path

import pytest

from finsight.agent import load_agent_settings
from finsight.agent.checks import NOT_FOUND, check_answer, numbers_in
from finsight.agent.graph import FinSightAgent
from finsight.agent.llm import GeminiLLM, LLMError, LLMReply, ToolCall
from finsight.agent.tools import ToolBox, calculate, tool_declarations
from finsight.evaluation.answer_eval import number_match, score_answer, summarize_answers
from finsight.evaluation.questions import EvalQuestion
from finsight.financials.extract import Figure
from finsight.financials.store import write_database
from finsight.retrieval.keyword import ChunkRecord

ROOT = Path(__file__).resolve().parents[1]
COMPANIES = ["Infosys", "TCS"]


def _fig(company, year, metric, value, page):
    return Figure(company, year, metric, value, "₹ crore", value, "₹ crore", "Statement of Profit and Loss",
                  "Consolidated, Ind AS", page, page - 2, f"Row | {value:,.0f}")


@pytest.fixture
def db(tmp_path):
    figs = [_fig("TCS", "2024-25", "profit_attributable_to_owners", 48553, 181),
            _fig("TCS", "2023-24", "profit_attributable_to_owners", 45908, 181),
            _fig("Infosys", "2024-25", "profit_attributable_to_owners", 26713, 277),
            _fig("Infosys", "2023-24", "profit_attributable_to_owners", 26233, 277)]
    return write_database(figs, tmp_path / "financials.db")


class FakeSearcher:
    companies = COMPANIES

    def search(self, query, company=None, k=5):
        chunks = [ChunkRecord("infosys_p17_c0", "Infosys", "2024-25", 17, 15,
                              "Infosys Topaz is an AI-first set of services, solutions and platforms."),
                  ChunkRecord("tcs_p13_c0", "TCS", "2024-25", 13, 11, "TCS has 607,979 employees.")]
        if company is not None and company not in self.companies:
            raise ValueError(f"Unknown company {company!r}")
        return [(c, 1.0) for c in chunks if company in (None, c.company)][:k]


class FakeLLM:
    """Returns scripted replies in order and records whether tools were allowed on each turn."""
    model = "fake-model"

    def __init__(self, replies):
        self.replies, self.allowed, self.notes = list(replies), [], []

    def start(self, question):
        return [("user", question)]

    def reply(self, history, system, tools, allow_tools=True):
        self.allowed.append(allow_tools)
        if not self.replies:
            raise LLMError("script ran out")
        r = self.replies.pop(0)
        return r(history) if callable(r) else r

    def add_reply(self, history, reply):
        return history + [("model", reply.text, reply.tool_calls)]

    def add_tool_results(self, history, calls, results):
        return history + [("tool", results)]

    def add_user_note(self, history, text):
        self.notes.append(text)
        return history + [("user", text)]


def _agent(replies, db, **kw):
    return FinSightAgent(FakeLLM(replies), FakeSearcher(), db, COMPANIES, **kw)


# ---- calculator and tools -------------------------------------------------------------------

def test_calculate():
    assert calculate("(48553 - 45908) / 45908 * 100") == pytest.approx(5.7615, abs=1e-4)
    assert calculate("2,55,324 / 10") == 25532.4
    for bad in ("__import__('os')", "abs(-3)", "x + 1", "2 ** 100"):
        with pytest.raises(ValueError):
            calculate(bad)


def test_tool_declarations_list_companies_and_metrics():
    decl = {d["name"]: d for d in tool_declarations(COMPANIES)}
    assert set(decl) == {"search_reports", "get_financial_figure", "compare_companies", "calculate"}
    assert decl["get_financial_figure"]["parameters"]["properties"]["company"]["enum"] == COMPANIES
    assert "revenue" in decl["compare_companies"]["parameters"]["properties"]["metric"]["enum"]


def test_toolbox_runs_tools_and_numbers_sources(db):
    box = ToolBox(FakeSearcher(), db)
    found = box.run("search_reports", {"query": "Topaz", "company": "Infosys"})
    assert found["results"][0]["source_id"] == "S1" and found["results"][0]["pdf_page"] == 17
    figs = box.run("get_financial_figure", {"company": "tcs", "metric": "profit_attributable_to_owners"})
    assert [f["source_id"] for f in figs["figures"]] == ["S2", "S3"] and figs["figures"][0]["value"] == 48553
    ranking = box.run("compare_companies", {"metric": "profit_attributable_to_owners"})["ranking"]
    assert [r["company"] for r in ranking] == ["TCS", "Infosys"]
    assert box.sources["S2"].kind == "financial statement" and box.sources["S2"].pdf_page == 181
    assert box.run("calculate", {"expression": "1/0"})["error"]
    assert "Known metrics" in box.run("get_financial_figure", {"company": "TCS", "metric": "sales"})["error"]
    assert "Unknown company" in box.run("search_reports", {"query": "x", "company": "Acme"})["error"]
    assert box.run("delete_everything", {})["error"].startswith("Unknown tool")


def test_toolbox_null_arguments_become_errors_not_crashes(db):
    """Found in the Stage 7 web app check: a null company crashed the request (500) instead of telling the model."""
    box = ToolBox(FakeSearcher(), db)
    assert "error" in box.run("get_financial_figure", {"company": None, "metric": "revenue"})
    assert box.run("search_reports", {"query": "Topaz", "company": None})["results"]
    assert "error" in box.run("calculate", {"expression": None})


# ---- citation check -----------------------------------------------------------------------

def test_check_answer(db):
    box = ToolBox(FakeSearcher(), db)
    out = [box.run("get_financial_figure", {"company": "TCS", "metric": "profit_attributable_to_owners"}),
           box.run("calculate", {"expression": "(48553 - 45908) / 45908 * 100"})]
    good = "TCS profit grew 5.76% to ₹48,553 crore in FY 2024-25 [S1], from ₹45,908 crore [S2]."
    assert check_answer(good, box.sources, out).passed
    assert check_answer("Profit was ₹4,855.3 crore in 2025 [S1].", box.sources, out).passed     # /10 conversion, year ignored
    bad = check_answer("TCS profit was ₹50,000 crore [S9].", box.sources, out)
    assert not bad.passed and any("S9" in p for p in bad.problems) and any("50000" in p for p in bad.problems)
    assert "cites no source" in check_answer("TCS profit was ₹48,553 crore.", box.sources, out).problems[0]
    nf = check_answer(NOT_FOUND + " I searched the TCS report.", box.sources, out)
    assert nf.passed and nf.not_found


def test_numbers_in_ignores_years_dates_and_citations():
    assert numbers_in("FY 2024-25 revenue ₹2,55,324 crore [S12], up 6.0% in 2025") == [255324.0, 6.0]
    assert numbers_in("for the year ended March 31, 2025 [S1, S2] and 30 Sept 2024") == []


def test_grouped_citations_are_accepted(db):
    """Found in Colab run 2: answers citing [S1, S2] were wrongly marked as citing nothing."""
    box = ToolBox(FakeSearcher(), db)
    out = [box.run("search_reports", {"query": "Topaz", "company": "Infosys"}),
           box.run("get_financial_figure", {"company": "TCS", "metric": "profit_attributable_to_owners"})]
    result = check_answer("Topaz is an AI-first set of services [S1, S2]. Profit was ₹48,553 crore for the year "
                          "ended March 31, 2025 [S2; S3].", box.sources, out)
    assert result.passed and result.cited == ["S1", "S2", "S3"]


# ---- graph routes ---------------------------------------------------------------------------

def test_tool_then_answer(db):
    agent = _agent([
        LLMReply("", [ToolCall("get_financial_figure", {"company": "TCS", "metric": "profit_attributable_to_owners",
                                                        "fiscal_year": "2024-25"})]),
        LLMReply("TCS's profit for shareholders was ₹48,553 crore in FY 2024-25 [S1]."),
    ], db)
    result = agent.ask("What was TCS's net profit?")
    assert result.status == "answered" and result.tool_calls == 1 and result.llm_calls == 2
    assert result.citations[0]["pdf_page"] == 181 and result.steps[0]["tool"] == "get_financial_figure"
    assert result.model == "fake-model"


def test_failed_check_is_retried_then_passes(db):
    agent = _agent([
        LLMReply("", [ToolCall("search_reports", {"query": "Topaz", "company": "Infosys"})]),
        LLMReply("Infosys Topaz is an AI platform."),                       # no citation
        LLMReply("Infosys Topaz is an AI-first set of services [S1]."),
    ], db)
    result = agent.ask("What is Infosys Topaz?")
    assert result.status == "answered" and result.llm_calls == 3
    assert "citation check" in agent.llm.notes[0]


def test_failed_check_twice_is_unverified(db):
    agent = _agent([LLMReply("Revenue was ₹99,999 crore."), LLMReply("Revenue was ₹99,999 crore [S1].")], db)
    result = agent.ask("Revenue?")
    assert result.status == "unverified" and result.problems


def test_step_limit_switches_tools_off(db):
    call = LLMReply("", [ToolCall("search_reports", {"query": "employees", "company": "TCS"})])
    agent = _agent([call, call, LLMReply("TCS had 607,979 employees [S1].")], db, max_tool_calls=2)
    result = agent.ask("How many employees does TCS have?")
    assert agent.llm.allowed == [True, True, False]
    assert result.status == "answered" and result.tool_calls == 2
    assert any("used all tool calls" in n for n in agent.llm.notes)


def test_not_found_route(db):
    agent = _agent([LLMReply("", [ToolCall("search_reports", {"query": "share price October 2025"})]),
                    LLMReply(NOT_FOUND + " The reports end in March 2025.")], db)
    assert agent.ask("Share price on October 1, 2025?").status == "not_found"


def test_model_error_becomes_error_status(db):
    result = _agent([], db).ask("Anything?")
    assert result.status == "error" and "script ran out" in result.answer


# ---- answer scoring ---------------------------------------------------------------------------

def _q(qid, typ, answer, pages=(181,), company="TCS"):
    return EvalQuestion(qid, company, "2024-25", typ, "q", answer, tuple(pages))


@pytest.mark.parametrize("q, answer, expected", [
    (_q("A", "figure", "₹2,55,324 crore"), "Revenue was ₹2,55,324 crore [S1].", True),
    (_q("B", "figure", "₹2,55,324 crore"), "Revenue was ₹255,324 crore [S1].", True),
    (_q("C", "figure", "₹890,884 million"), "Revenue was ₹89,088.4 crore [S1].", True),          # million -> crore
    (_q("D", "comparison", "5.8% (₹45,908 crore to ₹48,553 crore)"), "It grew 5.76% [S3].", True),
    (_q("E", "comparison", "Decreased by 0.75%, from ..."), "Revenue fell by 0.75% [S2].", True),
    (_q("F", "figure", "₹2,55,324 crore"), "Revenue was ₹2,40,893 crore [S1].", False),
    (_q("G", "text", "An AI platform"), "Topaz is ... [S1].", None),
])
def test_number_match(q, answer, expected):
    assert number_match(q, answer) is expected


def test_score_and_summary():
    q1 = _q("TCS-01", "figure", "₹2,55,324 crore", pages=(181,))
    q2 = _q("TCS-07", "unanswerable", "Not in the report", pages=())
    r1 = {"answer": "₹2,55,324 crore [S1]", "status": "answered", "tool_calls": 1, "llm_calls": 2, "seconds": 1.5,
          "citations": [{"company": "TCS", "pdf_page": 181}]}
    r2 = {"answer": NOT_FOUND, "status": "not_found", "tool_calls": 1, "llm_calls": 2, "seconds": 1.0, "citations": []}
    s1, s2 = score_answer(q1, r1), score_answer(q2, r2)
    assert s1.number_match and s1.citation_page_hit and s1.abstention_correct
    assert s2.abstention_correct and s2.number_match is None
    summary = summarize_answers([s1, s2])
    assert summary["number_match"]["rate"] == 1.0 and summary["correct_not_found"]["rate"] == 1.0
    assert summary["false_not_found"] == 0 and summary["avg_tool_calls"] == 1.0


# ---- settings and the real client ------------------------------------------------------------

def test_agent_settings_and_missing_key():
    cfg = load_agent_settings(ROOT)
    assert cfg["models"] and cfg["max_tool_calls"] == 6 and cfg["temperature"] == 0.0
    with pytest.raises(LLMError, match="Secrets"):
        GeminiLLM("", cfg["models"])


def _fake_gemini(behaviour):
    """GeminiLLM with the real google-genai types and a fake client. behaviour: model name -> list of
    outcomes for successive calls ("ok", or an HTTP error code)."""
    from google.genai import errors, types

    class FakeModels:
        def __init__(self):
            self.requests, self.seen = [], {}

        def list(self):
            return [types.Model(name=f"models/{m}") for m in behaviour]

        def generate_content(self, model, contents, config=None):
            n = self.seen.get(model, 0)
            self.seen[model] = n + 1
            plan = behaviour[model]
            outcome = plan[min(n, len(plan) - 1)]
            if outcome != "ok":
                raise errors.ClientError(outcome, {"error": {"code": outcome, "message": f"fake {outcome}", "status": "X"}})
            self.requests.append((model, contents, config))
            call = types.Part(function_call=types.FunctionCall(name="calculate", args={"expression": "1+1"}, id="c1"))
            return types.GenerateContentResponse(candidates=[types.Candidate(
                content=types.Content(role="model", parts=[types.Part(text="Let me compute."), call]))])

    llm = GeminiLLM.__new__(GeminiLLM)
    llm._types, llm.temperature, llm.calls, llm.skipped = types, 0.0, 0, {}
    llm.max_retries, llm.retry_wait, llm.probe_wait = 1, 0.0, 0.0
    llm.client = type("C", (), {"models": FakeModels()})()
    return llm


def test_gemini_model_choice_probes_and_skips():
    llm = _fake_gemini({"gemini-a": [429, 429], "gemini-b": [404], "gemini-c": ["ok"], "gemini-d": ["ok"]})
    assert llm.pick_model(["gemini-z", "gemini-a", "gemini-b", "gemini-c", "gemini-d"]) == "gemini-c"
    assert llm.fallbacks == ["gemini-d"]
    assert set(llm.skipped) == {"gemini-z", "gemini-a", "gemini-b"} and llm.skipped["gemini-b"].startswith("404")
    with pytest.raises(LLMError, match="No usable model"):
        _fake_gemini({"gemini-a": [404]}).pick_model(["gemini-a"])


def test_gemini_switches_model_when_one_stops_working():
    llm = _fake_gemini({"gemini-a": ["ok", 404], "gemini-b": ["ok"]})
    llm.model = llm.pick_model(["gemini-a", "gemini-b"])
    assert llm.model == "gemini-a"
    reply = llm.reply(llm.start("q"), "system", tool_declarations(COMPANIES))   # gemini-a now answers 404
    assert llm.model == "gemini-b" and reply.tool_calls[0].name == "calculate"


def test_gemini_message_handling_with_real_types():
    """GeminiLLM's request and reply handling, with the real google-genai types (no network)."""
    llm = _fake_gemini({"gemini-2.5-flash": ["ok"]})
    llm.model = llm.pick_model(["gemini-2.5-flash"])
    history = llm.start("What is 1+1?")
    reply = llm.reply(history, "system text", tool_declarations(COMPANIES), allow_tools=False)
    assert reply.text == "Let me compute." and reply.tool_calls == [ToolCall("calculate", {"expression": "1+1"}, "c1")]
    _, sent, config = llm.client.models.requests[-1]
    assert config.tool_config.function_calling_config.mode == "NONE" and len(config.tools[0].function_declarations) == 4
    history = llm.add_tool_results(llm.add_reply(history, reply), reply.tool_calls, [{"result": 2.0}])
    assert history[-1].parts[0].function_response.id == "c1" and history[-2].role == "model"
