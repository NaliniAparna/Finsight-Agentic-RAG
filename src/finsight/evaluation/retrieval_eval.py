"""Measure how well search finds the page that holds each answer.

For every answerable test question, search returns its top chunks in order. A chunk is a
hit when its PDF page is one of the question's expected pages. From the rank of the first
hit we compute three standard measures:

- Recall@5:  share of questions with a hit in the top 5 chunks.
- Recall@10: the same for the top 10.
- MRR (mean reciprocal rank): the average of 1/rank of the first hit, counting 0 when there
  is no hit in the top 10. 1.0 means the right page always came first; 0.5 means second on average.

Unanswerable questions are left out here: they have no page to find. Stage 5 uses them.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from finsight.evaluation.questions import EvalQuestion

TOP_K = 10
RECALL_KS = (5, 10)

# search(question) -> hits in rank order; each hit is a dict with at least "pdf_page".
SearchFn = Callable[[EvalQuestion], list[dict]]


@dataclass
class QuestionResult:
    id: str
    company: str
    type: str
    expected_pages: list[int]
    retrieved_pages: list[int]
    retrieved_ids: list[str] = field(default_factory=list)
    first_hit_rank: int | None = None


def first_hit_rank(retrieved_pages: list[int], expected_pages) -> int | None:
    """Rank (1 = top) of the first retrieved chunk on an expected page, or None."""
    expected = set(expected_pages)
    for rank, page in enumerate(retrieved_pages, start=1):
        if page in expected:
            return rank
    return None


def score(results: list[QuestionResult], ks=RECALL_KS) -> dict:
    """Recall@k for each k, and MRR, over the given results."""
    n = len(results)
    if n == 0:
        return {"questions": 0, **{f"recall@{k}": None for k in ks}, "mrr": None}
    out = {"questions": n}
    for k in ks:
        out[f"recall@{k}"] = round(sum(1 for r in results if r.first_hit_rank and r.first_hit_rank <= k) / n, 3)
    out["mrr"] = round(sum(1 / r.first_hit_rank for r in results if r.first_hit_rank) / n, 3)
    return out


def summarize(results: list[QuestionResult]) -> dict:
    """Scores overall, per company and per question type."""
    def group(key):
        names = sorted({getattr(r, key) for r in results})
        return {name: score([r for r in results if getattr(r, key) == name]) for name in names}
    return {"overall": score(results), "by_company": group("company"), "by_type": group("type")}


def evaluate(questions: list[EvalQuestion], search: SearchFn, k: int = TOP_K) -> list[QuestionResult]:
    """Run search for every answerable question and record where the first hit landed."""
    results = []
    for q in questions:
        if not q.answerable:
            continue
        hits = search(q)[:k]
        pages = [int(h["pdf_page"]) for h in hits]
        results.append(QuestionResult(
            id=q.id, company=q.company, type=q.type,
            expected_pages=list(q.expected_pages),
            retrieved_pages=pages,
            retrieved_ids=[str(h.get("chunk_id", "")) for h in hits],
            first_hit_rank=first_hit_rank(pages, q.expected_pages),
        ))
    return results


def make_dense_search(collection, embedder, filter_by_company: bool, k: int = TOP_K) -> SearchFn:
    """Plain vector search, as the app does it today (no keyword search, no reranking).

    filter_by_company=True searches only the chunks of the company the question names.
    False searches all reports together, which also shows whether other companies' pages crowd out the right one.
    """
    def search(q: EvalQuestion) -> list[dict]:
        query = {"query_embeddings": embedder.encode([q.question]).tolist(), "n_results": k,
                 "include": ["metadatas", "distances"]}
        if filter_by_company:
            query["where"] = {"company": q.company}
        res = collection.query(**query)
        return [{"chunk_id": cid, "distance": dist, **meta}
                for cid, meta, dist in zip(res["ids"][0], res["metadatas"][0], res["distances"][0])]
    return search


def save_results(out_dir: Path, run_name: str, summary: dict, results: list[QuestionResult], info: dict) -> dict:
    """Write <run_name>.json (scores, settings, every question) and <run_name>.csv (one row per question)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run": run_name,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "info": info,
        "summary": summary,
        "results": [asdict(r) for r in results],
    }
    json_path = out_dir / f"{run_name}.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    csv_path = out_dir / f"{run_name}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "company", "type", "first_hit_rank", "expected_pages", "top10_pages"])
        for r in results:
            w.writerow([r.id, r.company, r.type, r.first_hit_rank or "",
                        " ".join(map(str, r.expected_pages)), " ".join(map(str, r.retrieved_pages))])
    return {"json": json_path, "csv": csv_path}
