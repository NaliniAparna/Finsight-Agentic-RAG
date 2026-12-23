# Stage 2b guide: test question set and retrieval baseline

## Why this stage exists

Until now the only evidence that search works was a few questions tried by hand. That cannot show
whether a change (a new chunk size, hybrid search, a reranker) makes things better or worse.
Stage 2b adds a fixed set of test questions with known answers and pages, and a script that scores search on them.
Every later stage is measured against the scores recorded here.

## The question set: eval/questions.jsonl

28 questions, 7 per company, in the same pattern for each company:

| Type | Per company | Example |
|---|---|---|
| figure | 4 | What was TCS's net profit for FY 2025? |
| comparison | 1 | How much did HCLTech's profit grow in FY 2025 compared with FY 2024? |
| text | 1 | What is Wipro's ai360 strategy? |
| unanswerable | 1 | What was Wipro's share price on October 1, 2025? |

Each line holds the question, the expected answer, and `expected_pages`: every PDF page whose text contains the answer.
Unanswerable questions have no pages. They are not scored here; Stage 5 uses them to check that the agent
says it cannot find the answer instead of inventing one.

The answers were drafted from the cleaned text saved by notebook 02 and are being checked against the PDFs by hand
(`reviewed` is false until then). Until the review is done, scores are provisional.

## How a question is scored

1. The question is turned into a vector with the same model as the chunks (all-MiniLM-L6-v2).
2. ChromaDB returns the 10 nearest chunks.
3. A chunk is a **hit** if its PDF page is one of the expected pages.
4. The **rank** is the position of the first hit (1 = top), or none if there is no hit in the top 10.

From the ranks of all answerable questions:

| Measure | Meaning | Worked example (ranks 1, 3, 7, none) |
|---|---|---|
| Recall@5 | share of questions with a hit in the top 5 | 2 of 4 = 0.50 |
| Recall@10 | share with a hit in the top 10 | 3 of 4 = 0.75 |
| MRR | average of 1/rank, 0 for no hit | (1 + 1/3 + 1/7 + 0) / 4 = 0.37 |

Recall says whether the answer reaches the LLM at all (the app passes the top chunks to it).
MRR says how high it is, which matters because the LLM pays most attention to the first chunks.

Search is run two ways:
- **filtered**: only the named company's chunks. This is how the app should search once it knows the company.
- **all reports**: all four reports together. This shows how often other companies' pages push the right one down.

## Files

| File | What it does |
|---|---|
| `src/finsight/evaluation/questions.py` | Loads the question file and checks it: unique IDs, valid types, page numbers, known companies, unanswerable questions without pages |
| `src/finsight/evaluation/retrieval_eval.py` | Rank of the first hit, Recall@k, MRR, totals per company and type, the dense search function, saving results |
| `eval/questions.jsonl` | The 28 questions |
| `tests/test_evaluation.py` | 16 tests, including the worked example above and a search against a small real ChromaDB collection |
| `notebooks/03_retrieval_eval_colab.ipynb` | Rebuilds the index from cached embeddings, runs both searches, prints the tables, saves results |

Results are saved to `data_processed/eval/baseline_dense_<filtered|all_reports>_<date>.json` and `.csv`.
The JSON records the model, chunk size, number of records, and a SHA-256 hash of the question file,
so a later score can be compared only with a baseline made from the same questions.

## Choices and their reasons

- **Page-level hits, not exact chunk matching.** A page often has 3 to 6 chunks, and the answer may sit in
  any of them. Matching on pages is simple to check by hand. The cost: a chunk from the right page that misses the
  exact figure still counts as a hit. Stage 5 checks the final answers themselves.
- **All pages that hold the answer count.** Revenue appears on the highlights page, the directors' report and the
  financial statements; finding any of them is a success. The cost: questions with many expected pages are easier.
- **Only plain vector search for now.** Keyword search and reranking belong to Stage 4, so their gain can be measured.

## Baseline results (Colab, 22 Dec 2026, questions not yet reviewed)

| Search | Recall@5 | Recall@10 | MRR |
|---|---|---|---|
| filtered by company | 0.79 | 0.92 | 0.57 |
| all reports | 0.79 | 0.92 | 0.59 |

The right page is in the top 10 for 22 of 24 questions but usually not first. Text questions score lowest
(MRR 0.36), and two questions are missed entirely (Infosys Topaz, Wipro employee count). These are the
numbers Stage 4 (hybrid search) has to beat.

## How to run

In Colab: open `notebooks/03_retrieval_eval_colab.ipynb`, Runtime > Run all, then Ctrl+S.
Locally: `python -m pytest tests/test_evaluation.py`.

## Interview lines

- "I built a 28-question evaluation set across four annual reports, with expected pages for every answer, and measured
  Recall@5, Recall@10 and MRR before changing the retrieval method."
- "Plain vector search reached Recall@10 of 0.92 but an MRR of only 0.57, so the right page usually reached the LLM but not at the top. That gap is what hybrid search in the next stage targets."
- "I scored search two ways, with and without a company filter, to measure how much cross-document confusion costs."
- "Every result file stores a hash of the question set and the model settings, so scores are only compared like with like."
