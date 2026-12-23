"""Tests for the test question set and the retrieval scores (Stage 2b)."""

import csv
import json
from pathlib import Path

import pytest

from conftest import FakeEmbedder
from finsight.config import load_settings
from finsight.evaluation.questions import EvalQuestion, load_questions
from finsight.evaluation.retrieval_eval import (
    QuestionResult, evaluate, first_hit_rank, make_dense_search, save_results, score, summarize,
)
from finsight.ingestion.chunker import Chunk
from finsight.vector_store import open_collection, replace_document

ROOT = Path(__file__).resolve().parents[1]


def _q(qid="X-01", company="Infosys", typ="figure", pages=(5,), question="What was revenue?"):
    return {"id": qid, "company": company, "fiscal_year": "2024-25", "type": typ, "question": question,
            "expected_answer": "1", "expected_pages": list(pages)}


def _write(tmp_path, items):
    path = tmp_path / "questions.jsonl"
    path.write_text("".join(json.dumps(i) + "\n" for i in items))
    return path


def _result(rank, company="Infosys", typ="figure"):
    return QuestionResult("q", company, typ, [1], [], first_hit_rank=rank)


# ---- scores ---------------------------------------------------------------

def test_first_hit_rank():
    assert first_hit_rank([9, 4, 5, 4], [4, 7]) == 2
    assert first_hit_rank([9, 8], [4]) is None
    assert first_hit_rank([], [4]) is None


def test_score_worked_example():
    # ranks 1, 3, 7 and one miss: recall@5 = 2/4, recall@10 = 3/4, MRR = (1 + 1/3 + 1/7 + 0) / 4
    s = score([_result(1), _result(3), _result(7), _result(None)])
    assert s == {"questions": 4, "recall@5": 0.5, "recall@10": 0.75, "mrr": round((1 + 1 / 3 + 1 / 7) / 4, 3)}


def test_score_empty():
    assert score([])["recall@5"] is None


def test_summarize_groups_by_company_and_type():
    s = summarize([_result(1, "TCS"), _result(None, "TCS", "text"), _result(2, "Wipro")])
    assert s["overall"]["questions"] == 3
    assert s["by_company"]["TCS"]["recall@5"] == 0.5
    assert s["by_type"]["text"]["recall@10"] == 0.0


def test_evaluate_skips_unanswerable_and_cuts_to_k():
    qs = [EvalQuestion("A", "Infosys", "2024-25", "figure", "q", "a", (3,)),
          EvalQuestion("B", "Infosys", "2024-25", "unanswerable", "q", "a", ())]
    fake_hits = [{"pdf_page": p, "chunk_id": f"c{p}"} for p in (8, 9, 3, 1, 2, 4, 5, 6, 7, 10, 11)]
    results = evaluate(qs, lambda q: fake_hits, k=10)
    assert [r.id for r in results] == ["A"]
    assert results[0].first_hit_rank == 3 and len(results[0].retrieved_pages) == 10


# ---- question file checks -------------------------------------------------

def test_load_questions_ok(tmp_path):
    qs = load_questions(_write(tmp_path, [_q(pages=[7, 5, 7]), _q("X-02", typ="unanswerable", pages=[])]))
    assert qs[0].expected_pages == (5, 7) and qs[0].answerable
    assert not qs[1].answerable


@pytest.mark.parametrize("items, message", [
    ([_q(), _q()], "duplicate id"),
    ([_q(typ="guess")], "type must be"),
    ([_q(typ="unanswerable", pages=[4])], "no expected pages"),
    ([_q(pages=[])], "at least one expected page"),
    ([{**_q(), "expected_pages": ["12"]}], "list of page numbers"),
    ([_q(company="Acme")], "unknown company"),
])
def test_load_questions_rejects_mistakes(tmp_path, items, message):
    with pytest.raises(ValueError, match=message):
        load_questions(_write(tmp_path, items), companies={"Infosys"})


def test_load_questions_bad_json(tmp_path):
    path = tmp_path / "questions.jsonl"
    path.write_text("{not json}\n")
    with pytest.raises(ValueError, match="line 1"):
        load_questions(path)


def test_real_question_file():
    """The project's own question set: well formed, 7 per company, one unanswerable each."""
    companies = {d.company for d in load_settings(ROOT).documents()}
    qs = load_questions(ROOT / "eval" / "questions.jsonl", companies=companies)
    assert len(qs) == 28
    for company in companies:
        mine = [q for q in qs if q.company == company]
        assert len(mine) == 7
        assert sum(not q.answerable for q in mine) == 1


# ---- search against a real (small) Chroma collection -----------------------

def test_dense_search_filter(tmp_path):
    emb = FakeEmbedder()
    col = open_collection(tmp_path / "chroma", "test")
    for company, n in (("Infosys", 4), ("TCS", 4)):
        chunks = [Chunk(f"{company.lower()}_p{p}", company, "2024-25", f"{company}.pdf", p, None, 0,
                        f"{company} page {p} text") for p in range(1, n + 1)]
        replace_document(col, chunks, emb.encode([c.text for c in chunks]))

    q = EvalQuestion("T-01", "TCS", "2024-25", "figure", "TCS page 3 text", "x", (3,))
    filtered = make_dense_search(col, emb, filter_by_company=True, k=3)(q)
    assert len(filtered) == 3 and {h["company"] for h in filtered} == {"TCS"}
    assert filtered[0]["chunk_id"] == "tcs_p3"          # same text, same fake vector, so it comes first
    everything = make_dense_search(col, emb, filter_by_company=False, k=8)(q)
    assert {h["company"] for h in everything} == {"Infosys", "TCS"}

    results = evaluate([q], make_dense_search(col, emb, filter_by_company=True, k=3), k=3)
    assert results[0].first_hit_rank == 1


def test_save_results(tmp_path):
    results = [QuestionResult("A", "TCS", "figure", [3, 4], [9, 3], ["c9", "c3"], 2)]
    paths = save_results(tmp_path / "eval", "baseline_test", summarize(results), results, {"model": "fake"})
    saved = json.loads(paths["json"].read_text())
    assert saved["summary"]["overall"]["mrr"] == 0.5 and saved["info"]["model"] == "fake"
    rows = list(csv.reader(open(paths["csv"])))
    assert rows[1] == ["A", "TCS", "figure", "2", "3 4", "9 3"]
