# Stage 4 guide: hybrid search

## Why this stage exists

The Stage 2b baseline showed that plain vector search usually gets the right page into the top 10
(Recall@10 0.92), but often not to the top (MRR 0.57). It also missed "What is Infosys Topaz?" entirely.
Vector search compares meanings, so it is weak at exact names and numbers. Keyword search is strong at
exactly those. This stage adds keyword search, combines the two, tries a reranker, and keeps whichever
method scores best on the test questions.

## Step 0: repairing the HCLTech text

While building Stage 3 we found that the HCLTech PDF drops the letter t after r or t in about half of
its pages: "report" becomes "repor", "committee" becomes "commitee", "https" becomes "htps". That is about
2,400 words on 235 of 423 pages, probably because those letter pairs are drawn as a single glyph with no
text mapping. Keyword search cannot match "report" against "repor", so the text is repaired before indexing.

The repair (`text_cleanup.repair_lost_t`) changes a word only when all three of these hold:
1. the word is not a known word,
2. adding one t after an r or a t gives a known word, and
3. there is exactly one such word.

Known words come from `config/vocabulary.txt`: words seen at least 3 times in the Infosys, TCS and Wipro
reports, which do not have this problem. The repair is switched on only for HCLTech (`repair_lost_t = true`
in `config/documents.toml`).

Checks:
- On HCLTech it makes 2,431 changes across 138 distinct words, such as repor→report (442 times),
  commitee→committee and htps→https.
- Run on the three clean reports as a test, it would change only 2 words in the whole text
  ("garner" and "Bhat"), which shows how rarely it fires wrongly. It is not run on those reports.
- On the 6 HCLTech test questions, keyword search ranks are the same with or without the repair. The gain
  is in text quality: answers and citations quote "Annual Report", not "Annual Repor".

Because HCLTech's text changes, its embeddings are computed again in notebook 05. The Stage 3 financial
figures do not change; the one row anchor that used the broken spelling now uses "attributable".

## The methods compared

| Method | How it ranks chunks |
|---|---|
| dense | cosine similarity of all-MiniLM-L6-v2 embeddings (the Stage 2b method) |
| keyword | BM25 over the same chunks |
| hybrid | the dense top 50 and the keyword top 50 merged by reciprocal rank fusion |
| hybrid + rerank | the hybrid top 20 re-ordered by the cross-encoder ms-marco-MiniLM-L-6-v2 |

**BM25** (`retrieval/keyword.py`, written in the project, about 40 lines) scores a chunk higher when it
contains the question's words, more so for rare words, with a correction so long chunks do not win just
by being long (k1 = 1.5, b = 0.75). The tokenizer:
- removes common words ("what", "the", "did")
- keeps words with digits, such as "ai360"
- removes the commas from numbers, so Indian "2,55,324" and international "255,324" both become 255324

**Reciprocal rank fusion** gives each chunk 1 / (60 + rank) points from each list and adds them. A chunk
both methods like comes first; a chunk only one method finds still gets in. It uses ranks, not scores, so
cosine and BM25 scores never have to be put on one scale.

**The cross-encoder** reads the question and a chunk together and scores how well the chunk answers it.
It is more accurate than comparing two separate vectors, but too slow to run on every chunk, so it only
re-orders the hybrid top 20.

## How the default is chosen

The rule was fixed before the results were seen: among the methods whose Recall@10 is at least the dense
method's, take the highest MRR (filtered by company). The reranker is kept only if it adds at least 0.03
MRR over hybrid, because it costs time on every question. Notebook 05 prints the choice. Every result is
saved in `data_processed/eval/stage4_<method>_<mode>_<date>.json` and `.csv`.

## Results (Colab, 22 Dec 2026, 24 questions, not yet reviewed)

| Method (filtered by company) | Recall@5 | Recall@10 | MRR | ms per question |
|---|---|---|---|---|
| dense (baseline) | 0.79 | 0.92 | 0.57 | 77 |
| keyword (BM25) | 0.75 | 0.83 | 0.63 | 21 |
| hybrid (RRF) | 0.79 | 0.92 | 0.62 | 60 |
| **hybrid + rerank** | **0.83** | **0.96** | **0.68** | 129 |

The rule chose hybrid + rerank. Text questions went from MRR 0.36 to 1.00, and comparison questions from
0.49 to 0.78. Figure questions did not improve (0.64 to 0.58), which is one reason the agent in Stage 5 takes
figures from the SQL table instead. One question (Wipro's employee count) is still not found by any method.

## Files

| File | What it does |
|---|---|
| `src/finsight/ingestion/text_cleanup.py` | adds `repair_lost_t`, `build_vocabulary`, `load_vocabulary` |
| `config/vocabulary.txt` | 6,603 known words with counts |
| `src/finsight/retrieval/keyword.py` | tokenizer, chunk loading, BM25 index with a company filter |
| `src/finsight/retrieval/hybrid.py` | keyword, hybrid (RRF) and reranked search functions |
| `tests/test_retrieval.py` | 24 tests: repair cases and refusals, number tokens, BM25 ranking and filter, RRF arithmetic, hybrid and reranker behaviour |
| `notebooks/05_hybrid_search_colab.ipynb` | rebuilds the index, scores all methods both ways, picks the default |

## Interview lines

- "I measured before choosing: dense, BM25, hybrid with reciprocal rank fusion, and a cross-encoder reranker,
  all scored on the same 24 questions, with the selection rule fixed in advance."
- "Hybrid search with a cross-encoder reranker raised MRR from 0.57 to 0.68 and Recall@10 from 0.92 to 0.96; text questions went from 0.36 to 1.00 MRR."
- "I wrote BM25 myself, with a tokenizer that treats Indian and international digit grouping as the same number."
- "I found a PDF that drops the letter t after r or t, and repaired it with a vocabulary-based rule that changes
  a word only when exactly one fix exists. I checked the rule against clean reports first: it would change 2 words in about 4,000 pages."
