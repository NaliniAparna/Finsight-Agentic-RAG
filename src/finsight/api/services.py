"""Everything the API needs, built once when the server starts.

If the vector index is empty (a fresh Colab session or a new container), it is restored from data_processed
(chunks and cached embeddings), so no PDF is needed; only if that fails are the PDFs ingested.
If no Gemini key is set, or no model answers, the API still starts: search and figures work, and
/ask explains what is missing instead of failing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from finsight.config import Settings, load_settings

log = logging.getLogger(__name__)


@dataclass
class Services:
    settings: Settings | None
    searcher: object
    db_path: Path
    companies: list[str]
    records: int
    agent: object | None = None
    agent_error: str | None = None
    model: str | None = None
    skipped_models: dict = field(default_factory=dict)


def build_services(settings: Settings | None = None, with_agent: bool = True) -> Services:
    from finsight.agent import gemini_api_key, load_agent_settings
    from finsight.agent.graph import FinSightAgent
    from finsight.agent.llm import GeminiLLM, LLMError
    from finsight.embeddings import SentenceTransformerEmbedder
    from finsight.ingestion.pipeline import restore_index_from_cache, run_ingestion
    from finsight.retrieval.searcher import ReportSearcher
    from finsight.vector_store import open_collection

    settings = settings or load_settings()
    collection = open_collection(settings.chroma_dir, settings.collection_name, settings.distance)
    if collection.count() == 0:
        try:
            log.info("Vector index is empty; restoring it from data_processed (no PDFs needed)")
            restore_index_from_cache(settings, collection)
        except ValueError as err:
            log.warning("Could not restore from the cache (%s); ingesting the PDFs instead", err)
            reports = run_ingestion(settings)
            failed = [r.company for r in reports if r.status != "ok"]
            if failed:
                raise RuntimeError(f"Ingestion failed for: {', '.join(failed)}")
            collection = open_collection(settings.chroma_dir, settings.collection_name, settings.distance)

    db_path = settings.processed_dir / "financials.db"
    if not db_path.exists():
        db_path = build_financials_db(settings)

    embedder = SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_batch_size,
                                           settings.normalize_embeddings)
    searcher = ReportSearcher.from_settings(settings, collection, embedder)
    searcher.search("warm up", k=1)                 # load the embedding and reranker models now, not on the first request
    companies = [d.company for d in settings.documents()]
    services = Services(settings, searcher, db_path, companies, collection.count())

    if with_agent:
        cfg = load_agent_settings(settings.root)
        try:
            llm = GeminiLLM(gemini_api_key(), cfg["models"], cfg["temperature"])
            services.agent = FinSightAgent(llm, searcher, db_path, companies, max_tool_calls=cfg["max_tool_calls"],
                                           max_check_retries=cfg["max_check_retries"],
                                           search_results=cfg["search_results"], source_chars=cfg["source_chars"])
            services.model, services.skipped_models = llm.model, llm.skipped
        except LLMError as err:
            services.agent_error = str(err)
            log.warning("Agent not available: %s", err)
    return services


def build_financials_db(settings: Settings) -> Path:
    """Build financials.db from the pages files, only if every figure is read and every check passes."""
    from finsight.evaluation.questions import load_questions
    from finsight.financials.checks import check_against_questions, check_complete, check_relations
    from finsight.financials.store import extract_all, write_database

    result = extract_all(settings)
    companies = [d.company for d in settings.documents()]
    checks = (check_complete(result.figures, companies, ["2024-25", "2023-24"]) + check_relations(result.figures)
              + check_against_questions(result.figures, load_questions(settings.root / "eval" / "questions.jsonl"), "2024-25"))
    failed = [f"{c.check} {c.company}: {c.detail}" for c in checks if not c.passed]
    if result.errors or failed:
        raise RuntimeError("Cannot build financials.db: " + "; ".join(result.errors + failed))
    log.info("Built financials.db (%d figures)", len(result.figures))
    return write_database(result.figures, settings.processed_dir / "financials.db")
