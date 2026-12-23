"""A small HTTP client for the FinSight API, used by the Streamlit app.

Every call returns (data, error): exactly one of them is None. The app shows the error as a message
and never crashes or shows a stack trace.
"""

from __future__ import annotations

import os

import requests

DEFAULT_URL = "http://localhost:8000"


class ApiClient:
    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or os.getenv("FINSIGHT_API_URL") or DEFAULT_URL).rstrip("/")

    def _call(self, method: str, path: str, timeout: float, **kw):
        try:
            response = requests.request(method, f"{self.base_url}{path}", timeout=timeout, **kw)
        except requests.ConnectionError:
            return None, f"The FinSight API is not reachable at {self.base_url}. Is the server running?"
        except requests.Timeout:
            return None, "The API took too long to answer. Try again in a moment."
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            if isinstance(detail, list):                     # FastAPI validation errors
                detail = "; ".join(str(d.get("msg", d)) for d in detail)
            return None, f"{detail}"
        return response.json(), None

    def health(self):
        return self._call("GET", "/health", timeout=10)

    def metrics(self):
        return self._call("GET", "/metrics", timeout=10)

    def ask(self, question: str):
        return self._call("POST", "/ask", timeout=300, json={"question": question})

    def search(self, query: str, company: str | None = None, k: int = 5):
        params = {"q": query, "k": k}
        if company:
            params["company"] = company
        return self._call("GET", "/search", timeout=60, params=params)

    def figures(self, company: str, metric: str, fiscal_year: str | None = None):
        params = {"company": company, "metric": metric}
        if fiscal_year:
            params["fiscal_year"] = fiscal_year
        return self._call("GET", "/figures", timeout=30, params=params)
