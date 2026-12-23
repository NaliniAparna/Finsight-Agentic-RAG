"""Search methods compared in Stage 4, all with the same interface as the Stage 2b evaluation:
search(question) -> hits in rank order, each a dict with chunk_id, pdf_page and company.

- keyword:  BM25 only
- hybrid:   vector search and BM25 combined with reciprocal rank fusion (RRF)
- reranked: the hybrid top 20 re-ordered by a cross-encoder

Reciprocal rank fusion: each list gives a chunk 1 / (k + rank) points, and the points are added.
A chunk ranked high by both methods wins; a chunk found by only one still gets in. k = 60 is the
value from the original paper (Cormack et al., 2009); it stops the top ranks from dominating.
Fusion uses ranks only, so the two methods' scores (cosine distance, BM25) never need to be on one scale.

A cross-encoder reads the question and one chunk together and scores how well the chunk answers it.
It is more accurate than comparing two separate vectors, but too slow to run on every chunk, so it only
re-orders a short list of candidates.
"""

from __future__ import annotations

from typing import Callable

from finsight.evaluation.questions import EvalQuestion
from finsight.retrieval.keyword import BM25Index, ChunkRecord

SearchFn = Callable[[EvalQuestion], list[dict]]

RRF_K = 60
CANDIDATES_PER_METHOD = 50
RERANK_TOP_N = 20
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


def _hit(chunk: ChunkRecord, score: float) -> dict:
    return {"chunk_id": chunk.chunk_id, "pdf_page": chunk.pdf_page, "company": chunk.company,
            "printed_page": chunk.printed_page, "score": score}


def make_keyword_search(index: BM25Index, filter_by_company: bool, k: int = 10) -> SearchFn:
    def search(q: EvalQuestion) -> list[dict]:
        company = q.company if filter_by_company else None
        return [_hit(c, s) for c, s in index.search(q.question, k=k, company=company)]
    return search


def reciprocal_rank_fusion(rankings: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Merge ranked lists of chunk ids. Ties are broken by chunk id so results are repeatable."""
    points: dict[str, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            points[chunk_id] = points.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(points.items(), key=lambda kv: (-kv[1], kv[0]))


def make_hybrid_search(dense: SearchFn, keyword: SearchFn, chunks_by_id: dict[str, ChunkRecord],
                       k: int = 10, rrf_k: int = RRF_K) -> SearchFn:
    """dense and keyword should each return about CANDIDATES_PER_METHOD hits."""
    def search(q: EvalQuestion) -> list[dict]:
        fused = reciprocal_rank_fusion([[h["chunk_id"] for h in dense(q)], [h["chunk_id"] for h in keyword(q)]], rrf_k)
        return [_hit(chunks_by_id[cid], score) for cid, score in fused[:k]]
    return search


class CrossEncoderReranker:
    """Wraps sentence-transformers' CrossEncoder; the model is downloaded on first use."""

    def __init__(self, model_name: str = RERANKER_MODEL):
        self.model_name = model_name
        self._model = None

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self._model is None:
            from sentence_transformers import CrossEncoder
            self._model = CrossEncoder(self.model_name)
        return [float(s) for s in self._model.predict([(query, t) for t in texts])]


def make_reranked_search(candidates: SearchFn, reranker, chunks_by_id: dict[str, ChunkRecord],
                         k: int = 10, top_n: int = RERANK_TOP_N) -> SearchFn:
    """Re-order the first top_n candidates by the reranker's score; the rest keep their order after them."""
    def search(q: EvalQuestion) -> list[dict]:
        hits = candidates(q)
        head, tail = hits[:top_n], hits[top_n:]
        scores = reranker.score(q.question, [chunks_by_id[h["chunk_id"]].text for h in head])
        order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
        reranked = [{**head[i], "score": scores[i]} for i in order]
        return (reranked + tail)[:k]
    return search
