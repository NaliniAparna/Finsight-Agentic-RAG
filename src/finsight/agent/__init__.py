"""The FinSight agent: Gemini with tools (report search, SQL figures, calculator), a step limit,
a citation check and real "not found" answers (Stage 5)."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path


def load_agent_settings(root: Path) -> dict:
    """The [agent] section of config/settings.toml."""
    with open(Path(root) / "config" / "settings.toml", "rb") as f:
        cfg = tomllib.load(f).get("agent", {})
    return {
        "models": list(cfg.get("models", ["gemini-2.5-flash"])),
        "temperature": float(cfg.get("temperature", 0.0)),
        "max_tool_calls": int(cfg.get("max_tool_calls", 6)),
        "max_check_retries": int(cfg.get("max_check_retries", 1)),
        "search_results": int(cfg.get("search_results", 5)),
        "source_chars": int(cfg.get("source_chars", 1200)),
    }


def gemini_api_key() -> str:
    """The key from the environment (a .env file locally, Colab Secrets in Colab). It is never printed."""
    return os.getenv("GEMINI_API_KEY", "").strip()
