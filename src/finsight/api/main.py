"""The FinSight REST API.

    GET  /health                      status, number of indexed chunks, the Gemini model in use
    GET  /companies, /metrics         what can be asked about
    POST /ask      {"question": ...}  the agent's answer with citations and the steps it took
    GET  /search?q=...&company=...    report passages (hybrid search + reranker)
    GET  /figures?company=...&metric=...&fiscal_year=...   statement figures from SQLite

Errors are returned as short JSON messages. Unexpected errors are logged on the server with an ID,
and the client gets only that ID, never a stack trace (the old Streamlit app showed tracebacks to users).

Run locally:  uvicorn finsight.api.main:app --port 8000
"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from finsight.financials.extract import METRICS
from finsight.financials.store import query_financials

log = logging.getLogger("finsight.api")


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Citation(BaseModel):
    id: str
    kind: str
    company: str
    fiscal_year: str
    pdf_page: int
    printed_page: int | None = None
    text: str


class Step(BaseModel):
    tool: str
    args: dict
    result: str


class AskResponse(BaseModel):
    question: str
    answer: str
    status: Literal["answered", "not_found", "unverified", "error"]
    citations: list[Citation]
    steps: list[Step]
    problems: list[str]
    tool_calls: int
    llm_calls: int
    seconds: float
    model: str


class SearchHit(BaseModel):
    chunk_id: str
    company: str
    fiscal_year: str
    pdf_page: int
    printed_page: int | None = None
    score: float
    text: str


def create_app(services=None) -> FastAPI:
    """services: an api.services.Services. Left out, it is built when the server starts."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.services is None:
            from finsight.api.services import build_services
            app.state.services = build_services()
        yield

    app = FastAPI(title="FinSight AI", version="2.0", lifespan=lifespan,
                  description="Questions about the FY 2024-25 annual reports of Infosys, TCS, Wipro and HCLTech.")
    app.state.services = services

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        error_id = uuid.uuid4().hex[:8]
        log.exception("Unexpected error %s on %s", error_id, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"Internal error (id {error_id}); see the server log."})

    def svc():
        return app.state.services

    @app.get("/health")
    def health():
        s = svc()
        return {"status": "ok", "records": s.records, "companies": s.companies,
                "agent_ready": s.agent is not None, "model": s.model, "agent_error": s.agent_error}

    @app.get("/companies")
    def companies():
        return svc().companies

    @app.get("/metrics")
    def metrics():
        return [{"metric": m, "description": d, "kind": k} for m, (d, k) in METRICS.items()]

    @app.post("/ask", response_model=AskResponse)
    def ask(body: AskRequest):
        s = svc()
        if s.agent is None:
            raise HTTPException(status_code=503, detail=f"The agent is not available: {s.agent_error}")
        return s.agent.ask(body.question.strip()).to_dict()

    @app.get("/search", response_model=list[SearchHit])
    def search(q: str = Query(min_length=2, max_length=300), company: str | None = None, k: int = Query(5, ge=1, le=10)):
        try:
            hits = svc().searcher.search(q, company=company, k=k)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        return [SearchHit(chunk_id=c.chunk_id, company=c.company, fiscal_year=c.fiscal_year, pdf_page=c.pdf_page,
                          printed_page=c.printed_page, score=round(float(score), 4), text=c.text) for c, score in hits]

    @app.get("/figures")
    def figures(company: str, metric: str, fiscal_year: str | None = None):
        try:
            return query_financials(svc().db_path, company, metric, fiscal_year)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))

    return app


app = create_app()
