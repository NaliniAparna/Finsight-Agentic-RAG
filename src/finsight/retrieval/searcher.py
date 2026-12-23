"""The search the app and the agent use: hybrid (vector + BM25) with cross-encoder reranking,
the method Stage 4 chose (Recall@10 0.96, MRR 0.68 on the test questions)."""

from __future__ import annotations

from dataclasses import dataclass

from finsight.config import Settings
from finsight.evaluation.retrieval_eval import make_dense_search
from finsight.ingestion.chunker import document_prefix
from finsight.retrieval.hybrid import (
    CANDIDATES_PER_METHOD, CrossEncoderReranker, make_hybrid_search, make_keyword_search, make_reranked_search,
)
from finsight.retrieval.keyword import BM25Index, ChunkRecord, load_chunks


@dataclass(frozen=True)
class Query:
    """What a search function needs: the text and, optionally, one company to search in."""
    question: str
    company: str | None = None


class ReportSearcher:
    def __init__(self, collection, embedder, chunks: list[ChunkRecord], reranker=None):
        self.chunks_by_id = {c.chunk_id: c for c in chunks}
        self.companies = sorted({c.company for c in chunks})
        bm25 = BM25Index(chunks)
        self.reranker = reranker if reranker is not None else CrossEncoderReranker()
        self._searches = {}
        for flag in (True, False):
            dense = make_dense_search(collection, embedder, flag, k=CANDIDATES_PER_METHOD)
            keyword = make_keyword_search(bm25, flag, k=CANDIDATES_PER_METHOD)
            hybrid = make_hybrid_search(dense, keyword, self.chunks_by_id, k=CANDIDATES_PER_METHOD)
            self._searches[flag] = make_reranked_search(hybrid, self.reranker, self.chunks_by_id, k=10)

    @classmethod
    def from_settings(cls, settings: Settings, collection, embedder, reranker=None) -> "ReportSearcher":
        files = [settings.processed_dir / f"{document_prefix(d.company, d.fiscal_year)}_chunks.jsonl"
                 for d in settings.documents()]
        return cls(collection, embedder, load_chunks([f for f in files if f.exists()]), reranker)

    def search(self, query: str, company: str | None = None, k: int = 5) -> list[tuple[ChunkRecord, float]]:
        """Top k chunks for the query, from one company's report if company is given."""
        if company is not None and company not in self.companies:
            raise ValueError(f"Unknown company {company!r}. Known companies: {', '.join(self.companies)}")
        hits = self._searches[company is not None](Query(query, company))[:k]
        return [(self.chunks_by_id[h["chunk_id"]], h["score"]) for h in hits]
