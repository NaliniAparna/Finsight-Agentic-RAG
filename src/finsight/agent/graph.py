"""The FinSight agent as a LangGraph state graph.

    question
       |
       v
    [agent] --tool calls--> [tools] --results--> back to [agent]
       |
       | final draft
       v
    [check] --problems, first time--> back to [agent] with the problems listed
       |
       v
     answer (status: answered / not_found / unverified)

- agent: one model turn. The model either asks for tools or writes an answer. After max_tool_calls
  tool calls, tools are switched off and the model must answer with what it has (the step limit).
- tools: runs the requested tools (agent/tools.py); each result carries source IDs.
- check: citations and numbers must come from tool results (agent/checks.py).

Compared with the old project, the route is chosen by the model through tool calls, not by keyword
rules, the "not found" route is reachable, and no figure is typed into the code.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from finsight.agent.checks import CheckResult, check_answer
from finsight.agent.llm import LLMError, ToolCall
from finsight.agent.prompts import FINAL_TURN_NOTE, check_feedback, system_prompt
from finsight.agent.tools import ToolBox, tool_declarations


class AgentState(TypedDict, total=False):
    question: str
    history: list
    box: ToolBox
    pending: list[ToolCall]
    tool_outputs: list[dict]
    steps: list[dict]
    answer: str
    check: CheckResult
    tool_calls: int
    llm_calls: int
    retries: int
    final_note_sent: bool
    status: str


@dataclass
class AgentResult:
    question: str
    answer: str
    status: str                       # answered, not_found, unverified or error
    citations: list[dict] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    tool_calls: int = 0
    llm_calls: int = 0
    seconds: float = 0.0
    model: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _short(result: dict) -> str:
    """One line describing a tool result, for the trace."""
    if "error" in result:
        return f"error: {result['error'][:120]}"
    if "results" in result:
        return "passages: " + ", ".join(f"{r['source_id']} {r['company']} p{r['pdf_page']}" for r in result["results"])
    if "figures" in result:
        return "figures: " + ", ".join(f"{f['source_id']} {f['fiscal_year']} {f['value']:,.2f}" for f in result["figures"])
    if "ranking" in result:
        return "ranking: " + ", ".join(f"{f['company']} {f['value']:,.2f}" for f in result["ranking"])
    if "result" in result:
        return f"{result['expression']} = {result['result']}"
    return str(result)[:120]


class FinSightAgent:
    def __init__(self, llm, searcher, db_path: Path, companies: list[str], max_tool_calls: int = 6,
                 max_check_retries: int = 1, search_results: int = 5, source_chars: int = 1200):
        self.llm, self.searcher, self.db_path = llm, searcher, Path(db_path)
        self.companies = companies
        self.max_tool_calls, self.max_check_retries = max_tool_calls, max_check_retries
        self.search_results, self.source_chars = search_results, source_chars
        self.system = system_prompt(companies)
        self.tools = tool_declarations(companies)
        self.graph = self._build()

    # ---- nodes ----
    def _agent(self, state: AgentState) -> dict:
        allow = state["tool_calls"] < self.max_tool_calls
        history, update = state["history"], {}
        if not allow and not state.get("final_note_sent"):
            history = self.llm.add_user_note(history, FINAL_TURN_NOTE)
            update["final_note_sent"] = True
        reply = self.llm.reply(history, self.system, self.tools, allow_tools=allow)
        update.update(history=self.llm.add_reply(history, reply), llm_calls=state["llm_calls"] + 1,
                      pending=reply.tool_calls if allow else [], answer=reply.text)
        return update

    def _tools(self, state: AgentState) -> dict:
        box, calls = state["box"], state["pending"]
        results = [box.run(c.name, c.args) for c in calls]
        steps = state["steps"] + [{"tool": c.name, "args": c.args, "result": _short(r)} for c, r in zip(calls, results)]
        return {"history": self.llm.add_tool_results(state["history"], calls, results), "pending": [],
                "tool_outputs": state["tool_outputs"] + results, "steps": steps,
                "tool_calls": state["tool_calls"] + len(calls)}

    def _check(self, state: AgentState) -> dict:
        result = check_answer(state["answer"], state["box"].sources, state["tool_outputs"])
        if result.passed:
            return {"check": result, "status": "not_found" if result.not_found else "answered"}
        if state["retries"] < self.max_check_retries:
            return {"check": result, "retries": state["retries"] + 1, "status": "retry",
                    "history": self.llm.add_user_note(state["history"], check_feedback(result.problems))}
        return {"check": result, "status": "unverified"}

    # ---- graph ----
    def _build(self):
        g = StateGraph(AgentState)
        g.add_node("agent", self._agent)
        g.add_node("tools", self._tools)
        g.add_node("check", self._check)
        g.set_entry_point("agent")
        g.add_conditional_edges("agent", lambda s: "tools" if s.get("pending") else "check",
                                {"tools": "tools", "check": "check"})
        g.add_edge("tools", "agent")
        g.add_conditional_edges("check", lambda s: "agent" if s["status"] == "retry" else "end",
                                {"agent": "agent", "end": END})
        return g.compile()

    def ask(self, question: str) -> AgentResult:
        start = time.time()
        box = ToolBox(self.searcher, self.db_path, self.search_results, self.source_chars)
        state: AgentState = {"question": question, "history": self.llm.start(question), "box": box, "pending": [],
                             "tool_outputs": [], "steps": [], "answer": "", "tool_calls": 0, "llm_calls": 0,
                             "retries": 0, "final_note_sent": False, "status": ""}
        try:
            final: dict[str, Any] = self.graph.invoke(state, config={"recursion_limit": 60})
        except LLMError as err:
            return AgentResult(question, f"The model could not answer: {err}", "error",
                               seconds=round(time.time() - start, 2), model=getattr(self.llm, "model", ""))
        model = getattr(self.llm, "model", "")      # read after the run: the client may have switched models
        check: CheckResult = final.get("check") or CheckResult(False, False, ["no check ran"])
        cited = [asdict(box.sources[c]) for c in check.cited if c in box.sources]
        return AgentResult(question=question, answer=final["answer"], status=final["status"], citations=cited,
                           steps=final["steps"], problems=check.problems, tool_calls=final["tool_calls"],
                           llm_calls=final["llm_calls"], seconds=round(time.time() - start, 2), model=model)
