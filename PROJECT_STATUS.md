# FinSight AI: project status

Last updated: 23 December 2026 (publishing)
Current stage: Stages 1 to 6 verified in Colab. Stage 7 (Docker, CI, deployment guide, final README, resume notes) built and
tested in Claude's sandbox; Docker and CI not yet run. The user approved all remaining stages at once (22 Dec 2026).
The question set is still unreviewed, so scores are provisional; the agent has not been re-scored after the Stage 5 fixes.

## Stage 1: structure and ingestion

### Completed
- Project structure with a `src/finsight` package, settings file and document list.
- Logging in place of print().
- PDF loader that keeps both the PDF page number and the printed page number.
- Page-aware chunker (same method as the original project).
- Embedding wrapper with on-disk cache.
- ChromaDB store that replaces one document at a time (no fixed record count).
- Command `python -m finsight.ingest` with `--skip-embeddings` and `--only`.
- Colab notebook `notebooks/01_ingest_colab.ipynb`.
- 20 pytest tests.
- Fix after Colab run 1: the ChromaDB index now lives on Colab's local disk (FINSIGHT_CHROMA_DIR); Step 5 runs inside the notebook; Step 6 stops with a clear message if the index is empty.

### Files created
config/settings.toml, config/documents.toml, src/finsight/__init__.py, src/finsight/config.py,
src/finsight/logging_setup.py, src/finsight/embeddings.py, src/finsight/vector_store.py, src/finsight/ingest.py,
src/finsight/ingestion/__init__.py, src/finsight/ingestion/pdf_loader.py, src/finsight/ingestion/chunker.py,
src/finsight/ingestion/pipeline.py, tests/conftest.py, tests/test_config.py, tests/test_ingestion.py,
tests/test_vector_store.py, tests/test_infosys_regression.py, notebooks/01_ingest_colab.ipynb,
pyproject.toml, requirements.txt, .env.example, .gitignore, README.md, PROJECT_STATUS.md, docs/STAGE_1_GUIDE.md

### Test results (Claude's sandbox, Python 3.13, pymupdf 2.2, chromadb 1.5.9)
| Check | Result |
|---|---|
| pytest, 20 tests (includes 3 on the real Infosys PDF) | 20 passed |
| pyflakes on src and tests | no warnings |
| `python -m finsight.ingest --skip-embeddings` on the Infosys PDF | 369 pages, 367 usable, 1,701 chunks, same IDs as the original project |
| Full pipeline into ChromaDB using the original saved MiniLM vectors | 1,701 stored; searching with the page 283 cash-flow vector returns that chunk first |
| Printed page detection | found on 345 of 369 pages; PDF page 283 = printed page 311 |
| Notebook steps simulated in a folder path with spaces | tests and ingestion ran |

### Colab run 1 (17 Dec 2026, T4 GPU)
| Step | Result |
|---|---|
| 1 Find folder | passed |
| 2 Install | passed (only warnings about other Colab packages) |
| 3 Tests | 18 passed |
| 4 Extract and chunk | Infosys 369 pages, 367 usable, 1,701 chunks |
| 5 Embeddings and ChromaDB | 1,701 stored; embeddings identical to the original project's (cosine 1.0 on every chunk, checked by Claude) |
| 6 Search | FAILED: "Error finding id" from ChromaDB; the index stored on Google Drive was not usable |

Fix verified in Claude's sandbox: with the Colab-made embeddings and the index on local disk, Step 5 reused the embeddings
(no model load), stored 1,701 chunks, and a search with the page 283 cash-flow vector returned page 283 first.

### Colab run 2 (17 Dec 2026)
Steps 1 to 4 passed (19 tests). Step 5 FAILED: "Collection expecting embedding with dimension of 16, got 384".
Cause (a bug in the tests): the notebook sets FINSIGHT_CHROMA_DIR, and the tests read it too, so the tests' fake
16-number vectors were written into the real index before Step 5. Reproduced in Claude's sandbox.
Fix: tests now clear FINSIGHT_HOME and FINSIGHT_CHROMA_DIR before running (conftest.py); the vector store gives a clear
message if vector sizes do not match; Step 1 empties the local index folder at the start of each session.
Verified in Claude's sandbox: with FINSIGHT_CHROMA_DIR set, the tests leave the index folder untouched, and the full
notebook order (tests, then Step 5 with the Colab embeddings, then Step 6) gives 1,701 stored and 1,701 records.

### Colab run 3 (17 Dec 2026): all steps passed
| Step | Result |
|---|---|
| 1 Find folder | passed; index on local disk /content/finsight_chroma |
| 2 Install | passed (warnings only, about google-adk and tweepy, which the project does not use) |
| 3 Tests | 20 passed |
| 4 Extract and chunk | Infosys 369 pages, 367 usable, 1,701 chunks |
| 5 Embeddings and ChromaDB | 1,701 stored, saved embeddings reused |
| 6 Search | 1,701 records; top 5 for the consolidated operating cash-flow question: PDF pages 30, 284, 315, 195, 283 |

Baseline observation from Step 6: plain vector search puts PDF page 283 fifth, and the result shown is the start of the
page, not the chunk with the 35,694 figure (infosys_fy25_p283_c1600). This is the retrieval weakness the old project hid
with a hard-coded page rule. Stage 2 will measure it over many questions; Stage 4 (hybrid search) aims to fix it.

### Colab run 4 (17 Dec 2026): all four reports
| Company | Pages (usable) | Chunks | Stored |
|---|---|---|---|
| Infosys | 369 (367) | 1,701 | 1,701 |
| TCS | 336 (333) | 1,505 | 1,505 |
| Wipro | 520 (518) | 2,182 | 2,182 |
| HCLTech | 423 (418) | 1,741 | 1,741 |
Total 7,129 chunks. A check of the extracted text found that the TCS PDF's font maps digits to wrong symbols
(the revenue figure could not be found), and printed page numbers were found on only 5% of HCLTech pages.
Both are addressed in Stage 2a.

## Stage 2a: text clean-up and quality checks (approved 17 Dec 2026)

### Completed (Claude's sandbox)
- text_cleanup.py: common clean-up for all documents; broken-font repair only when detected (20+ wrong digit symbols).
- quality.py: per-document quality measures before and after clean-up, warnings, data_processed/quality_report.json.
- diagnostics.py: compares PyMuPDF normal extraction with the inhibit-spaces option and recommends a setting.
- pdf_loader.py: printed page numbers found from the document's usual page-number gap; per-document inhibit_spaces option.
- pipeline.py: clean-up and quality checks in the flow; embedding cache also checks the chunk text; per-run overrides.
- logging_setup.py: only the project's logger is configured (no library noise or duplicate lines in Colab).
- notebooks/02_text_cleanup_colab.ipynb and docs/STAGE_2A_GUIDE.md.

### Files created
src/finsight/ingestion/text_cleanup.py, src/finsight/ingestion/quality.py, src/finsight/ingestion/diagnostics.py,
tests/test_text_cleanup.py, tests/test_quality_and_pages.py, notebooks/02_text_cleanup_colab.ipynb, docs/STAGE_2A_GUIDE.md

### Files modified
src/finsight/config.py, src/finsight/logging_setup.py, src/finsight/ingest.py, src/finsight/ingestion/pdf_loader.py,
src/finsight/ingestion/pipeline.py, config/settings.toml, config/documents.toml, tests/test_ingestion.py,
tests/test_infosys_regression.py, README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 37 passed |
| pyflakes | no warnings |
| Clean-up on the real extracted text of the four reports | only TCS marked broken; 7,362 characters replaced, 2,236 number lines fixed; TCS revenue 2,55,324 found in 8 places (0 before); Infosys, Wipro, HCLTech unchanged apart from common clean-up |
| Printed page detection on the real reports | HCLTech 5% to 97%, Wipro 52% to 74%, TCS 90%, Infosys 87% (PDF 283 = printed 311 still correct) |
| Infosys with clean-up | still 1,701 chunks; cash-flow chunk on PDF page 283 intact |
| Notebook 02 simulated (synthetic PDFs for the other three companies, fake embedder) | all steps ran |

### Colab run of notebook 02 (18 Dec 2026, T4 GPU)
| Step | Result |
|---|---|
| 1 Find folder | passed; 4 PDFs in data_raw |
| 2 Install | passed (only warnings about other Colab packages: google-adk, tweepy) |
| 3 Tests | 37 passed |
| 4 Spacing check | TCS split words 9.71 -> 0.0 per 1,000 with inhibit spaces, glued words 0.0 -> 0.0; Infosys 0.0 either way. TCS page 2 reads "Jamsetji Nusserwanji Tata" instead of "Jams etj i Nu s s erw an j i Tata". Decision: inhibit spaces on for TCS only |
| 5 Ingestion | Infosys 1,701, TCS 1,468 (was 1,505), Wipro 2,182, HCLTech 1,741; all stored; total 7,092 |
| 6 Quality | TCS wrong digit symbols 3,659 -> 0, odd characters 6.16 -> 0.29 per 1,000; no warnings left for any report; printed page found: Infosys 87%, TCS 90%, Wipro 76%, HCLTech 97% |
| 7 Revenue figure in stored text | Infosys 1,62,990 (8 pages), TCS 2,55,324 (8 pages, was 0), Wipro 890,884 (7 pages), HCLTech 1,17,055 (1 page) |
| 8 One search per company (top 5) | figure page in top 5 for Infosys, TCS, HCLTech; not for Wipro |

Note: TCS has fewer chunks because removing the stray spaces makes the text shorter.

### Follow-up change after the Colab run
- config/documents.toml: `inhibit_spaces = true` for TCS, so every future run uses it without the notebook override.
- tests/test_config.py: new test checks that only TCS has this option. pytest now 38 passed (sandbox).

### Open issues
- Wipro: the revenue page was not in the top 5 of a single search. One query is not a measurement; Stage 2b will measure retrieval on a proper question set.
- Wipro printed page numbers found on 76% of pages (some pages, e.g. PDF page 44, have none). Answers can still cite the PDF page.
- The old Gemini keys must be revoked (from the audit). No keys are used so far in v2.

- Wipro: the ₹ sign is extracted as "H" (e.g. "H6 per share"). Found while drafting the test questions; not fixed yet.
- TCS: inhibit_spaces joins some numbers in tables (PDF page 139 reads "6,07,9795,96,327"). Ordinary text is fine. Not fixed yet.

## Stage 2b: test question set and retrieval baseline (approved 21 Dec 2026)

### Completed (Claude's sandbox)
- eval/questions.jsonl: 28 questions, 7 per company (4 figure, 1 comparison, 1 text, 1 unanswerable), drafted from the cleaned text, with every PDF page that holds each answer.
- Review sheet for the user: Claude Sheet "FinSight Stage 2b test questions (review)", columns "Your check" and "Your correction".
- src/finsight/evaluation/questions.py: loads and checks the question file.
- src/finsight/evaluation/retrieval_eval.py: rank of first hit, Recall@5, Recall@10, MRR, totals by company and type, dense search with and without the company filter, saving results (JSON and CSV).
- notebooks/03_retrieval_eval_colab.ipynb and docs/STAGE_2B_GUIDE.md.
- The user chose to build notebook 03 before the review; after the review only eval/questions.jsonl changes and notebook 03 is run again.

### Files created
src/finsight/evaluation/__init__.py, src/finsight/evaluation/questions.py, src/finsight/evaluation/retrieval_eval.py,
eval/questions.jsonl, tests/test_evaluation.py, notebooks/03_retrieval_eval_colab.ipynb, docs/STAGE_2B_GUIDE.md

### Files modified
README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 54 passed (16 new) |
| pyflakes | no warnings |
| Every expected page checked to contain the answer string in the stored text | yes (pages found by text search; a few lists chosen by hand, noted in the file) |
| Notebook 03 simulated: real Infosys PDF plus synthetic PDFs for Step 4 (second run reuses all embeddings), then the real 7,092 chunks with a stand-in word-count embedder for Steps 5 to 8 | all steps ran; result files written. The scores from that run are NOT a baseline (the real model cannot be downloaded in the sandbox) |

### Colab run of notebook 03 (22 Dec 2026): baseline
Steps 1 to 5 as expected: 54 passed; all four reports ok with embeddings reused; 7,092 records; 28 questions (24 scored), 0 reviewed.

Plain vector search (all-MiniLM-L6-v2, 1,000-character chunks, top 10), 24 answerable questions:

| | filtered by company: R@5 / R@10 / MRR | all reports: R@5 / R@10 / MRR |
|---|---|---|
| overall | 0.79 / 0.92 / 0.57 | 0.79 / 0.92 / 0.59 |
| Infosys | 0.83 / 0.83 / 0.72 | 0.83 / 0.83 / 0.72 |
| TCS | 0.83 / 1.00 / 0.61 | 0.83 / 1.00 / 0.69 |
| Wipro | 0.67 / 0.83 / 0.58 | 0.67 / 0.83 / 0.58 |
| HCLTech | 0.83 / 1.00 / 0.37 | 0.83 / 1.00 / 0.36 |
| figure (16) | 0.88 / 0.94 / 0.64 | 0.88 / 0.94 / 0.67 |
| comparison (4) | 0.75 / 1.00 / 0.49 | 0.75 / 1.00 / 0.49 |
| text (4) | 0.50 / 0.75 / 0.36 | 0.50 / 0.75 / 0.36 |

Results saved: data_processed/eval/baseline_dense_filtered_20261222.json/.csv and baseline_dense_all_reports_20261222.json/.csv.

What it shows:
- The right page reaches the top 10 for 22 of 24 questions, but it is often not first (MRR 0.57): the LLM would get the answer, but not at the top.
- Not in the top 10: INF-06 (What is Infosys Topaz?) and WIP-03 (Wipro employees). Low ranks: WIP-05 (8), HCL-06 (9), TCS-04 (6).
- Text questions are weakest (MRR 0.36). HCLTech has the lowest MRR (0.37): its highlights pages lose to other pages.
- The company filter makes almost no difference here, because every question names the company. Small differences between the two runs (e.g. TCS-02 rank 2 filtered, 1 unfiltered) come from ChromaDB's approximate search, not from the filter.
- With 24 questions, one question changes a recall score by about 0.04, so only clear differences should be read as real.

### Open issues
- The question set is not yet reviewed against the PDFs (0 of 28). Review before Stage 4, which is judged against this baseline.

## Stage 3: key financial figures in SQL (approved 22 Dec 2026)

### Completed (Claude's sandbox)
- 11 metrics x 4 companies x 2 years = 88 figures from the consolidated Ind AS statements (P&L, balance sheet, cash flow).
- config/financials.toml: PDF page and row label for each company and metric (44 entries).
- Extraction refuses unsafe rows (missing or repeated label, one number, wrapped totals, a note beside one amount).
- Checks: complete (4), consistent (8, one per company and year), matches question figures (8), growth matches report text (4). All 24 pass.
- SQLite database built in a temporary folder and copied into data_processed (SQLite on a Drive mount is unreliable).
- query_financials(company, metric, year) with aliases and error messages listing valid choices; table view; CSV export.
- Wipro converted from ₹ million to ₹ crore; reported value and unit kept.

### Files created
config/financials.toml, src/finsight/financials/__init__.py, extract.py, checks.py, store.py,
tests/test_financials.py, notebooks/04_financials_sql_colab.ipynb, docs/STAGE_3_GUIDE.md

### Files modified
README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 83 passed, 1 skipped (the real-data test skips without pages files) |
| pytest with the real pages files present | 84 passed |
| pyflakes | no warnings |
| Extraction on the real cleaned text of all four reports | 88 figures, no errors |
| All 24 checks | pass |
| Notebook 04 simulated with the real pages files | every step ran; database 88 rows |

Sample (FY 2024-25, ₹ crore): revenue Infosys 162,990; TCS 255,324; Wipro 89,088.4 (890,884 million); HCLTech 117,055.
Infosys operating cash flow 35,694 (FY25) and 25,210 (FY24): the two numbers the old project typed into its code now come from the statement.

### Colab run of notebook 04 (22 Dec 2026)
| Step | Result |
|---|---|
| 3 Tests | 84 passed (the real-data test ran) |
| 4 Extraction | 88 figures, no errors |
| 5 Checks | 24 of 24 passed |
| 6 Database | data_processed/financials.db and financials.csv written; 88 rows |
| 7 FY 2024-25 table | same values as in the sandbox |
| 8 Queries | TCS profit with PDF page 181; revenue growth HCLTech 6.50%, Infosys 6.06%, TCS 5.99%, Wipro -0.75%; net margin TCS 19.0%, Infosys 16.4%, HCLTech 14.9%, Wipro 14.7% |

Note: the first run on 22 Dec was saved before Steps 6 to 8 had run; the second run completed all steps.

### Open issues
- HCLTech's PDF loses some "t" characters in the second half ("atributable", "Annual Repor"; about 16 pages with "atributable"). Matters for keyword search in Stage 4; check before then.
- Stage 2b question set still unreviewed (0 of 28).

### Exact next step
Stage 4 (approved 22 Dec 2026); see below.

## Stage 4: hybrid search (approved 22 Dec 2026; user chose to go ahead without reviewing the questions)

### Completed (Claude's sandbox)
- HCLTech lost-t repair: the PDF drops t after r or t ("repor", "commitee", "htps") in 235 of 423 pages. Vocabulary-based repair, switched on only for HCLTech: 2,431 words fixed (138 distinct). Run on the clean reports as a test it would change 2 words ("garner", "Bhat").
- config/vocabulary.txt: 6,603 words seen 3+ times in the Infosys, TCS and Wipro reports.
- config/financials.toml: HCLTech anchor now "attributable" (matches the repaired text).
- BM25 keyword search written in the project (no new package); number tokens ignore digit grouping.
- Hybrid search: dense top 50 + BM25 top 50 merged by reciprocal rank fusion (k = 60).
- Optional cross-encoder reranker (ms-marco-MiniLM-L-6-v2) on the hybrid top 20.
- Selection rule fixed in advance: highest MRR among methods with Recall@10 at least the dense method's; the reranker is kept only for +0.03 MRR over hybrid.
- notebooks/05_hybrid_search_colab.ipynb and docs/STAGE_4_GUIDE.md.

### Files created
src/finsight/retrieval/__init__.py, keyword.py, hybrid.py; config/vocabulary.txt; tests/test_retrieval.py;
notebooks/05_hybrid_search_colab.ipynb; docs/STAGE_4_GUIDE.md

### Files modified
src/finsight/config.py (repair_lost_t option), src/finsight/ingestion/text_cleanup.py (lost-t repair, vocabulary),
src/finsight/ingestion/pipeline.py (passes the option and vocabulary), config/documents.toml (HCLTech repair_lost_t = true),
config/financials.toml (HCLTech anchor), README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 101 passed, 1 skipped (102 passed once the real pages files are present) |
| pyflakes | no warnings |
| Keyword search (BM25) on the real chunks, 24 questions, filtered | Recall@5 0.75, Recall@10 0.83, MRR 0.63; text questions MRR 1.00. BM25 needs no model, so this is the same result Colab will give |
| Same, before the HCLTech repair | MRR 0.63; HCLTech questions unchanged (the repair improves text quality, not these 6 questions) |
| Notebook 05 simulated (real chunks; stand-in embedder and reranker) | every step ran; 8 result files written. Dense, hybrid and rerank numbers from that run are not real |

### Colab run of notebook 05 (22 Dec 2026, T4)
Step 3: all ok; HCLTech embeddings recomputed, 2,431 lost-t words repaired; 7,093 records (HCLTech 1,742 chunks). Step 4: 102 passed.

24 answerable questions (unreviewed):

| Method | filtered: R@5 / R@10 / MRR / ms per question | all reports: R@5 / R@10 / MRR / ms |
|---|---|---|
| Stage 2b baseline | 0.79 / 0.92 / 0.57 | |
| dense | 0.79 / 0.92 / 0.57 / 77 | 0.79 / 0.92 / 0.59 / 11 |
| keyword (BM25) | 0.75 / 0.83 / 0.63 / 21 | 0.75 / 0.79 / 0.54 / 14 |
| hybrid (RRF) | 0.79 / 0.92 / 0.62 / 60 | 0.75 / 0.92 / 0.59 / 30 |
| **hybrid + rerank** | **0.83 / 0.96 / 0.68 / 129** | 0.83 / 0.92 / 0.63 / 117 |

MRR by type (filtered): text 0.36 (dense) to 1.00 (hybrid + rerank); comparison 0.49 to 0.78; figure 0.64 to 0.58.

Chosen by the fixed rule: **hybrid + rerank** (Recall@10 0.96, MRR 0.68; +0.11 MRR over dense, at about 130 ms per question).
Results: data_processed/eval/stage4_*_20261222.json and .csv (8 runs).

What it shows:
- The two baseline misses are solved: "What is Infosys Topaz?" now ranks 1st (was not in the top 10).
- Figure questions do not improve (MRR 0.64 to 0.58). In Stage 5 these are answered from the SQL table, not from text search.
- Still not found by any method: WIP-03 (Wipro employees, expected pages 15 and 117).
- The first dense timing (77 ms) includes model warm-up; the all-reports dense run (11 ms) is closer to the real cost.

## Stage 5: the agent (approved 22 Dec 2026 as part of "all remaining stages")

### Completed (Claude's sandbox)
- LangGraph StateGraph with three nodes: agent (Gemini function calling), tools, check. Step limit: 6 tool calls, then tools are switched off.
- Tools: search_reports (hybrid + rerank via the new retrieval/searcher.py), get_financial_figure and compare_companies (SQLite), calculate (safe AST evaluator).
- Source IDs (S1, S2, ...) for every passage and figure; tool errors go back to the model with the valid choices.
- Check: citations must exist; numbers of 10 or more must come from tool results (rounding and crore/million allowed). One rewrite, then status "unverified".
- "Not found" answers, scored on the 4 unanswerable questions.
- Gemini client picks the first available model from the [agent] models list and switches to the next on a quota error; retries 429/500/503 with backoff.
- Answer scoring: number match, citation page, correct and false "not found", tool calls and time.
- eval/questions.jsonl: statement page added to INF-01 and INF-05 (276) and HCL-05 (338). The figure is printed there in international digit grouping. The review sheet was updated too.

### Files created
src/finsight/agent/__init__.py, tools.py, checks.py, prompts.py, llm.py, graph.py; src/finsight/retrieval/searcher.py;
src/finsight/evaluation/answer_eval.py; tests/test_agent.py; notebooks/06_agent_colab.ipynb; docs/STAGE_5_GUIDE.md

### Files modified
config/settings.toml ([agent] section), requirements.txt (google-genai==2.12.1, langgraph==1.2.17), eval/questions.jsonl (3 pages added),
docs/STAGE_4_GUIDE.md (results), README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 122 passed, 1 skipped (123 passed with the real pages files present) |
| pyflakes | no warnings |
| Notebook 06 simulated (real chunks, real financial table, stand-in embedder, reranker and a scripted model) | every step ran: 28 questions answered or "not found", scoring and saving worked. Scores from that run are not real |

### Colab run 1 of notebook 06 (22 Dec 2026): failed at the model, fixed
- Steps 1 to 5 fine: key found, 7,093 records, 88 figures with 24 of 24 checks, 123 passed; model chosen: gemini-3.6-flash.
- Every Gemini call got 429 (free-tier limit) on gemini-3.6-flash and gemini-3.5-flash. The fallback gemini-2.5-flash answered 404
  ("no longer available to new users"). After that, all 28 questions failed at once with the same 404. No answers, so no scores.
- Fix: before use, each model now gets a one-line test request (a 429 gets one more try after 20 s), and the first that answers is chosen.
  A 403 or 404 during the run, or a 429 after all retries, switches to the next model. Error logs show the model and Gemini's message.
  The model list no longer has the 2.5 models; flash-lite models were added. Notebook 06 stops after 3 errors in a row.
  2 new tests (125 in Colab).

### Colab run 2 of notebook 06 (22 Dec 2026): the agent answers
Model test: gemini-3.6-flash and gemini-3.5-flash refused with 429 ("You exceeded your current quota", free tier), so gemini-3.5-flash-lite
was used for every question (a few 429s were absorbed by the retry). 125 tests passed.

28 questions (not yet reviewed), one run:

| Measure | Result |
|---|---|
| Number match (figure and comparison, 20) | 15 of 20 (0.75) |
| Citation page (answerable, 24) | 18 of 24 (0.75) |
| Correct "not found" (4 unanswerable) | 4 of 4 |
| False "not found" | 1 (WIP-03, Wipro employees: the passage is not found by search, as in Stage 4) |
| Unverified answers | 4 (see below) |
| Errors | 0 |
| Average per question | 1.5 tool calls, 2.7 model calls, 3.3 s |

Example (Step 6): "How much did TCS's profit attributable to shareholders grow?" The agent got both years from SQL (page 181), used calculate,
and answered 5.76% with citations [S1] and [S2], in 3 s.

What the misses show:
- INF-02, TCS-02, HCL-02 (net profit): the agent gave profit for the year including non-controlling interests (₹26,750 / ₹48,797 / ₹17,399 crore),
  which is the second figure in each expected answer, not the attributable figure. Correct numbers, different definition. Fix: the prompt now
  says that "net profit" means profit attributable to shareholders.
- WIP-02: the same definition issue, in ₹ crore (13,218).
- 4 unverified (INF-06, WIP-01, WIP-02, HCL-04) were caused by two check bugs, not wrong answers: grouped citations "[S1, S2, S3]" were not read
  as citations, and the day in "March 31, 2025" was treated as an unsupported number. Both are fixed and tested (2 new tests).
- Text answers (Topaz, WisdomNext, ai360, AI Force) match the expected answers when read.
- TCS-03 and HCL-03: the agent gave total employees and the permanent count; the permanent count matched.

Results: data_processed/eval/stage5_agent_20261222.json and .csv. Final agent scores will be taken again after the fixes (notebook 08,
with the reviewed questions).

### Not tested yet
- The agent after the three fixes above (prompt wording, grouped citations, dates); it needs a new run.

### Exact next step
Done (run 2 above). The re-score after the fixes is part of notebook 08, after the question review.


## Stage 6: API and web app (22 Dec 2026)

### Completed (Claude's sandbox)
- FastAPI server: /health, /companies, /metrics, POST /ask, /search, /figures, plus /docs. Input validation; 400 errors list valid choices;
  503 when the agent is not configured; 500 responses carry only an error ID (no stack traces).
- Startup (api/services.py): rebuilds an empty vector index from cached embeddings, builds financials.db if missing (only when all checks
  pass), warms up the models, and picks a Gemini model. Without a key the server still serves search and figures.
- Streamlit app as a thin client of the API: Ask tab with status badge, Sources panel and steps; Figures tab with chart and table in
  Indian digit grouping; Search tab. All API errors are shown as messages.

### Files created
src/finsight/api/__init__.py, services.py, main.py; src/finsight/ui/__init__.py, client.py, format.py, streamlit_app.py;
tests/test_api.py; notebooks/07_api_and_app_colab.ipynb; docs/STAGE_6_GUIDE.md

### Files modified
requirements.txt (fastapi==0.168.4, uvicorn==0.54.0, streamlit==1.66.1, requests, httpx), README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 134 passed, 1 skipped (135 in Colab) |
| pyflakes | no warnings |
| Real Uvicorn server with stand-in models, real chunks and figures | started; /health 200 (7,093 records), /ask answered with citations, /figures, /search, /docs 200 |
| Real Streamlit server against it | started (health ok) |
| Streamlit script in AppTest | renders, answers a question with sources; API down shows a message |

### Colab run of notebook 07 (22 Dec 2026): all steps passed
| Step | Result |
|---|---|
| Tests | 135 passed |
| API start | up after 130 s; 7,093 records, agent ready, model gemini-3.5-flash-lite (3.6-flash and 3.5-flash refused with 429, about 40 s of the wait) |
| /ask "Which company had the highest revenue in FY 2024-25?" | answered in 6.77 s with 4 statement citations: TCS ₹2,55,324 crore p181, Infosys ₹1,62,990 p276, HCLTech ₹1,17,055 p337, Wipro ₹89,088.40 crore p272 |
| /figures | 200 |
| Web app | started ("Web app is up") |

The API log shows only the notebook's own requests, so the web app was probably not opened in the browser before the servers
were stopped. The browser view is still not confirmed.

Two small fixes after this run: the API docs link printed ".../colab.devdocs" (proxyPort gives no trailing slash), now "/docs"
is added correctly in notebook 07 (outputs kept); and the model list now starts with gemini-3.5-flash-lite (see Stage 7).

### Not tested yet
- The web app in a browser.

### Exact next step
Done. Optional: open the web app from notebook 07 and send Claude a screenshot.


## Stage 7: Docker, CI, deployment guide, final documents (22 Dec 2026)

### Completed (Claude's sandbox)
- The API now restores an empty vector index from data_processed alone (chunks plus cached embeddings), with checks on chunk IDs,
  text hash and embedding model; it falls back to ingesting the PDFs if the cache does not match. A deployed server needs about
  25 MB of processed data and no PDFs.
- [agent] models list starts with gemini-3.5-flash-lite (the only model family with quota on the project's free key), saving about 40 s at start.
- Dockerfile (Python 3.12, CPU-only PyTorch, both models downloaded at build time, non-root user), docker/start.sh (api, ui or all),
  docker-compose.yml (API and web app, key from .env, health check), .dockerignore.
- GitHub Actions workflow: pyflakes, pytest, Docker build.
- README rewritten with the real results and an architecture diagram; docs/DEPLOYMENT.md (Docker, Hugging Face Spaces, AWS EC2);
  docs/RESUME_AND_INTERVIEW.md (resume points with recorded numbers only, interview answers).

### Files created
Dockerfile, docker/start.sh, docker-compose.yml, .dockerignore, .github/workflows/ci.yml, docs/DEPLOYMENT.md, docs/RESUME_AND_INTERVIEW.md

### Files modified
src/finsight/ingestion/pipeline.py (restore_index_from_cache), src/finsight/api/services.py, config/settings.toml (model order),
tests/test_ingestion.py (1 new test), notebooks/07_api_and_app_colab.ipynb (docs link), README.md, PROJECT_STATUS.md

### Test results (Claude's sandbox)
| Check | Result |
|---|---|
| pytest | 135 passed, 1 skipped (Infosys PDF not present) |
| pyflakes | no warnings |
| API start with the real chunks of all four reports, cached embeddings (stand-in embedder), financials.db, and no PDFs | index restored: 7,093 records; /health 200 with agent ready (scripted stand-in model); /search 200 |
| Changed cache | refused with "do not match" (test) |
| docker-compose.yml and ci.yml | valid YAML; start.sh passes a shell syntax check |

### Not tested yet
- docker build and docker compose up (the sandbox has no Docker engine).
- The GitHub Actions workflow (runs only on GitHub).
- Any public deployment (Hugging Face Space or EC2).

### Web app redesign and fixes (23 Dec 2026, user request)
- Notebook 07: Run all no longer stops the servers (Step 8 has a STOP_SERVERS switch); each run stops servers left over from an
  earlier run (an old keyless API kept answering after a rerun, seen by the user); new Step 6b takes the README screenshots.
- Web app redesigned: header banner with original artwork (logo, illustration, pipeline diagram; no company logos), revenue cards
  with growth and source page, answer card with status badge and source cards, grouped FY 2023-24 vs FY 2024-25 chart (Altair) with
  growth table, search results with highlighted words, a "How it works" tab with the measured scores. Theme in .streamlit/config.toml.
  All API text is HTML-escaped (tested).
- Bug found while testing the app: a tool call with "company": null crashed the request (500). Null arguments are now treated as
  missing and become an error message to the model (test added).
- tools/capture_screenshots.py: opens the app in a headless browser, asks one example question, waits for the real answer and
  saves five pictures to docs/images/.
- Files created: src/finsight/ui/style.py, src/finsight/ui/assets/logo.svg, hero.svg, pipeline.svg, .streamlit/config.toml,
  tools/capture_screenshots.py. Modified: src/finsight/ui/streamlit_app.py, format.py, src/finsight/agent/tools.py,
  tests/test_api.py, tests/test_agent.py, notebooks/07_api_and_app_colab.ipynb, README.md, docs/RESUME_AND_INTERVIEW.md.
- Tests (sandbox): 138 passed, 1 skipped; pyflakes clean. The app was run against the real chunks and figures with stand-in
  models and checked in a headless browser (all four tabs and the screenshot script ran). The Ask answer in that check came from
  the scripted stand-in model, so those pictures are design checks only and are not used in the README.
- Colab run of the new notebook 07 (23 Dec 2026): 139 passed; API up in 85 s with gemini-3.1-flash-lite; /ask answered TCS
  ₹2,55,324 crore [S1] p181 in 1.25 s; Step 6b saved all five screenshots (the Ask picture shows a real checked answer).
- User report: clicking a sidebar question did nothing visible. Cause: answers always appear in the Ask tab and Streamlit tabs
  cannot be switched by code, so on another tab the answer was out of sight. Fix: the tabs are now a view switcher; a sidebar
  question opens the Ask view, and a progress box shows while the answer is being prepared. Test added
  (test_sidebar_question_opens_ask_view); checked in a headless browser (question clicked while on Figures, answer shown in Ask).
  Tests: 139 passed, 1 skipped. Not yet confirmed by the user in Colab.

## Publishing (23 Dec 2026)
- Colab run of notebook 07 after a fresh runtime: 140 passed; API up in 75 s (gemini-3.5-flash-lite); /ask answered the revenue
  question with all four companies and their statement pages; Step 6b saved the five README screenshots (real answers).
- Release folder prepared for a new public GitHub repo "FinSight-AI" (user uploads it through the GitHub website):
  code, tests, settings, the 28 questions, notebooks 01 to 07 with their Colab outputs, docs and screenshots, and the
  processed data the app needs (chunks, cached embeddings, financials.db; 19 MB). PDFs and docs/RESUME_AND_INTERVIEW.md
  are not included. .gitignore now keeps those data files and ignores the rest of data_processed.
- Public demo: .github/workflows/deploy-space.yml and tools/deploy_space.py publish the app to a Hugging Face Docker Space
  after the tests pass on main (needs the GitHub secrets HF_TOKEN and, optionally, GEMINI_API_KEY).
- Checks on the release folder: 135 passed, 5 skipped (they need the PDFs or pages files); pyflakes clean; no API key
  found in any file; deploy script dry run lists 67 files (19.2 MB); the API started from the release data alone with
  7,093 records (stand-in models). Not tested yet: the GitHub Actions runs, the Docker build and the Space itself.

### Unresolved issues
- The 28 questions are unreviewed; all scores are provisional.
- The agent has not been re-scored after the Stage 5 fixes (prompt wording, grouped citations, dates).
- WIP-03 (Wipro employees) is not found by any search method.
- The old Gemini keys in Doc "G" and the old notebooks must be revoked by the user.

### Exact next step
0. User: run the new notebooks/07_api_and_app_colab.ipynb (turn on GEMINI_API_KEY notebook access first); Step 6b saves the screenshots.
1. User: review the 28 questions in the review sheet and mark any wrong expected answer or page.
2. Claude: build notebook 08 (final retrieval and agent scores with the reviewed questions), then update the README numbers.
3. User, when ready: choose where to publish (GitHub push, then Hugging Face Space or EC2) and follow docs/DEPLOYMENT.md.
