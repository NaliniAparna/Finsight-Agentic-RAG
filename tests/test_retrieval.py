"""Tests for the lost-t repair, BM25 keyword search, fusion and reranking (Stage 4)."""

from pathlib import Path

import pytest

from finsight.config import load_settings
from finsight.evaluation.questions import EvalQuestion
from finsight.evaluation.retrieval_eval import evaluate
from finsight.ingestion.pdf_loader import PageRecord
from finsight.ingestion.text_cleanup import build_vocabulary, clean_pages, load_vocabulary, repair_lost_t
from finsight.retrieval.hybrid import (
    make_hybrid_search, make_keyword_search, make_reranked_search, reciprocal_rank_fusion,
)
from finsight.retrieval.keyword import BM25Index, ChunkRecord, load_chunks, tokenize

ROOT = Path(__file__).resolve().parents[1]
VOCAB = {"report": 50, "reporting": 20, "committee": 30, "https": 40, "attributable": 12, "partner": 9,
         "parties": 15, "par": 10, "porter": 6, "tutor": 6, "for": 900}


# ---- lost-t repair ----------------------------------------------------------

@pytest.mark.parametrize("broken, fixed", [
    ("Annual Repor 2024-25", "Annual Report 2024-25"),
    ("Audit Commitee", "Audit Committee"),
    ("visit htps://www.hcltech.com", "visit https://www.hcltech.com"),
    ("Profit atributable to", "Profit attributable to"),
    ("REPORING", "REPORTING"),
    ("paries and parner", "parties and partner"),
])
def test_repair_lost_t(broken, fixed):
    assert repair_lost_t(broken, VOCAB)[0] == fixed


def test_repair_leaves_known_and_unclear_words_alone():
    text = "par for report Vijayakumar"           # known words, and a name with no repair
    assert repair_lost_t(text, VOCAB) == (text, 0)
    assert repair_lost_t("tuor", VOCAB) == ("tuor", 0)   # 'tutor' needs a t after 'u', which is not the pattern


def test_repair_counts_words():
    assert repair_lost_t("repor and repor", VOCAB)[1] == 2


def test_clean_pages_repairs_only_when_asked():
    page = PageRecord("HCLTech", "2024-25", "x.pdf", 3, None, 20, "Audit Commitee repor")
    unchanged, info = clean_pages([page])
    assert unchanged[0].text == "Audit Commitee repor" and info.lost_t_words_repaired == 0
    fixed, info = clean_pages([page], repair_t=True, vocabulary=VOCAB)
    assert fixed[0].text == "Audit Committee report" and info.lost_t_words_repaired == 2
    with pytest.raises(ValueError, match="vocabulary"):
        clean_pages([page], repair_t=True)


def test_build_vocabulary_and_real_file():
    assert build_vocabulary(["Report report REPORT a b"], min_count=3) == {"report": 3}
    vocab = load_vocabulary(ROOT / "config" / "vocabulary.txt")
    assert vocab["report"] > 100 and "repor" not in vocab
    flags = {d.company: d.repair_lost_t for d in load_settings(ROOT).documents()}
    assert flags == {"Infosys": False, "TCS": False, "Wipro": False, "HCLTech": True}


# ---- tokenizer and BM25 -----------------------------------------------------

def test_tokenize_numbers_both_formats_and_stopwords():
    assert tokenize("Revenue was ₹2,55,324 crore") == ["revenue", "255324", "crore"]
    assert tokenize("255,324 and 12.56.") == ["255324", "12.56"]
    assert tokenize("What is Wipro's ai360 strategy?") == ["wipro", "ai360", "strategy"]


def _chunks():
    texts = [
        ("infosys_p10", "Infosys", 10, "Infosys Topaz is an AI-first set of services, solutions and platforms."),
        ("infosys_p30", "Infosys", 30, "Revenues grew 6.1% to 1,62,990 crore in fiscal 2025."),
        ("infosys_p31", "Infosys", 31, "The Board met six times during the year. The Board approved the report."),
        ("tcs_p69", "TCS", 69, "Revenue from operations was 2,55,324 crore. TCS AI WisdomNext was launched."),
        ("tcs_p70", "TCS", 70, "Employees: 607,979 as of March 31, 2025."),
    ]
    return [ChunkRecord(cid, co, "2024-25", page, None, text) for cid, co, page, text in texts]


def _q(question, company="Infosys", pages=(10,)):
    return EvalQuestion("Q", company, "2024-25", "text", question, "a", tuple(pages))


def test_bm25_ranks_exact_words_first():
    index = BM25Index(_chunks())
    top = index.search("What is Infosys Topaz?", k=3)
    assert top[0][0].chunk_id == "infosys_p10"
    # Indian grouping in the text, international in the query: still found.
    assert index.search("255,324", k=1)[0][0].chunk_id == "tcs_p69"


def test_bm25_company_filter_and_no_zero_scores():
    index = BM25Index(_chunks())
    hits = index.search("revenue crore", k=10, company="TCS")
    assert [c.chunk_id for c, _ in hits] == ["tcs_p69"]
    assert index.search("zebra", k=5) == []


def test_bm25_needs_chunks():
    with pytest.raises(ValueError):
        BM25Index([])


def test_load_chunks(tmp_path):
    path = tmp_path / "x_chunks.jsonl"
    path.write_text('{"chunk_id": "a", "company": "TCS", "fiscal_year": "2024-25", "pdf_page": 3, '
                    '"printed_page": null, "text": "hello", "source_file": "t.pdf", "char_start": 0}\n')
    assert load_chunks([path]) == [ChunkRecord("a", "TCS", "2024-25", 3, None, "hello")]


# ---- fusion and reranking ---------------------------------------------------

def test_reciprocal_rank_fusion():
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]], k=60)
    assert [cid for cid, _ in fused] == ["b", "a", "d", "c"]          # b is in both lists
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_hybrid_and_evaluation():
    chunks = _chunks()
    by_id = {c.chunk_id: c for c in chunks}
    index = BM25Index(chunks)
    keyword = make_keyword_search(index, filter_by_company=True, k=50)

    def dense(q):                                                       # a stand-in vector search
        return [{"chunk_id": "infosys_p31", "pdf_page": 31}, {"chunk_id": "infosys_p10", "pdf_page": 10}]

    hybrid = make_hybrid_search(dense, keyword, by_id, k=10)
    hits = hybrid(_q("What is Infosys Topaz?"))
    assert hits[0]["chunk_id"] == "infosys_p10" and hits[0]["company"] == "Infosys"
    assert evaluate([_q("What is Infosys Topaz?")], hybrid)[0].first_hit_rank == 1


class FakeReranker:
    """Scores a chunk by how many question words it contains."""
    def score(self, query, texts):
        words = set(tokenize(query))
        return [len(words & set(tokenize(t))) for t in texts]


def test_reranker_reorders_only_the_head():
    by_id = {c.chunk_id: c for c in _chunks()}
    order = ["infosys_p31", "infosys_p30", "infosys_p10", "tcs_p70"]
    candidates = lambda q: [{"chunk_id": cid, "pdf_page": by_id[cid].pdf_page} for cid in order]
    reranked = make_reranked_search(candidates, FakeReranker(), by_id, k=10, top_n=3)
    ids = [h["chunk_id"] for h in reranked(_q("Infosys Topaz AI services"))]
    assert ids[0] == "infosys_p10" and ids[-1] == "tcs_p70"            # tcs_p70 was outside the top 3
