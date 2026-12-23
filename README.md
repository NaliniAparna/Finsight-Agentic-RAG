# FinSight AI

An AI assistant that answers questions about the FY 2024-25 annual reports of four Indian IT companies
(Infosys, TCS, Wipro, HCLTech). Every answer cites the report page it came from, figures come from the
financial statements, and the assistant says "I could not find this in the annual reports" instead of guessing.

This is version 2 of my M.Tech (Data Science) project "Financial Intelligence AI", rebuilt in stages. Each stage
was tested before the next one started; the full log is in `PROJECT_STATUS.md`.

## What it does

- **Ask** a question in plain English: "Which company had the highest revenue in FY 2024-25?"
  The agent looks up the four revenue figures in the statements and answers with a source for each one
  (TCS ₹2,55,324 crore, page 181; Infosys ₹1,62,990 crore, page 276; HCLTech ₹1,17,055 crore, page 337;
  Wipro ₹89,088.40 crore, page 272), in about 7 seconds.
- **Figures**: 88 key statement figures (revenue, profit, EPS, assets, cash flow) for both years, as a chart and a table.
- **Search**: the passages behind any answer, with company and page, and the search words highlighted.
- **Revenue cards and How it works**: FY 2024-25 revenue and growth for each company, the pipeline diagram and the measured scores.

## Screenshots

| Ask, with sources | Figures |
|---|---|
| ![Ask tab: answer with page citations](docs/images/ask.png) | ![Figures tab: revenue compared across companies](docs/images/figures.png) |
| **Search** | **How it works** |
| ![Search tab: report passages](docs/images/search.png) | ![How it works tab: pipeline and results](docs/images/how_it_works.png) |

The pictures are taken automatically by `tools/capture_screenshots.py` (Step 6b of notebook 07) from a real run.

## Architecture

```mermaid
flowchart LR
    PDF[Annual report PDFs] --> ING[Ingestion<br/>PyMuPDF, font repair,<br/>printed page numbers]
    ING --> CH[Chunks<br/>1,000 chars, page-aware]
    CH --> EMB[MiniLM embeddings<br/>cached on disk]
    EMB --> VDB[(ChromaDB)]
    CH --> BM25[BM25 index]
    ING --> FIN[Statement extractor<br/>with checks]
    FIN --> SQL[(SQLite<br/>88 figures)]

    subgraph Agent [LangGraph agent]
        LLM[Gemini<br/>function calling] --> TOOLS[Tools]
        TOOLS --> LLM
        LLM --> CHECK[Citation and<br/>number check]
        CHECK -- fails once --> LLM
    end

    VDB --> HYB[Hybrid search<br/>rank fusion + reranker]
    BM25 --> HYB
    HYB --> TOOLS
    SQL --> TOOLS
    CHECK --> API[FastAPI]
    API --> UI[Streamlit app]
```

The agent's tools are `search_reports` (hybrid search), `get_financial_figure` and `compare_companies` (SQL), and
`calculate` (a safe arithmetic evaluator, so the model never does maths in its head). Before an answer is returned,
a check confirms that every cited source exists and that every number of 10 or more appears in a tool result.
If not, the model rewrites once; if it still fails, the answer is marked "unverified".

## Results

All numbers below come from real runs in Google Colab (December 2026) on a set of 28 test questions
(figures, comparisons, text questions and 4 questions the reports cannot answer). The questions have not yet had a
second review, so treat the scores as provisional.

**Search** (does the right page appear in the results?)

| Method | Recall@5 | Recall@10 | MRR |
|---|---|---|---|
| Vector search (baseline) | 0.79 | 0.92 | 0.57 |
| BM25 keyword search | 0.75 | 0.83 | 0.63 |
| Hybrid (rank fusion) | 0.79 | 0.92 | 0.62 |
| **Hybrid + cross-encoder reranker** (used) | **0.83** | **0.96** | **0.68** |

The reranker was chosen by a rule fixed before the run. On text questions MRR went from 0.36 to 1.00.

**Agent** (gemini-3.5-flash-lite, one run, before three fixes described in `PROJECT_STATUS.md`)

| Measure | Result |
|---|---|
| Correct number (20 figure and comparison questions) | 15 of 20 |
| Cited the expected page (24 answerable questions) | 18 of 24 |
| Said "not found" on the 4 unanswerable questions | 4 of 4 |
| Said "not found" wrongly | 1 |
| Errors | 0 |
| Average per question | 1.5 tool calls, 3.3 seconds |

Three of the five number misses were a definition issue (profit for the year instead of profit attributable to
shareholders), now fixed in the prompt. Four "unverified" answers were caused by two bugs in the check (grouped
citations, dates), now fixed and covered by tests. The agent has not been re-scored since these fixes.

**Tests**: 140 pytest tests, all passed in Colab (23 Dec 2026). On GitHub, 5 of them are skipped because they need the PDFs, which are not in the repository, plus a GitHub
Actions workflow that runs them with a lint check and a Docker build.

## Running it

### Google Colab (how the project was developed)
Open each notebook in `notebooks/` and choose Runtime > Run all. Notebook 01 or 02 builds the index, 04 builds the
figures database, 06 scores the agent, 07 starts the API and the web app. Notebooks 06 and 07 need a Gemini API key
in Colab Secrets as `GEMINI_API_KEY`.

### Docker (on your own computer or a server)
Needs Docker and a Gemini key. The processed data the app needs is in `data_processed/` (the PDFs are not needed).

```bash
cp .env.example .env          # then put your key in .env as GEMINI_API_KEY=...
docker compose up --build
```

API with interactive docs: http://localhost:8000/docs. Web app: http://localhost:8501.
Without a key, search and figures still work and `/ask` returns a clear message.
Hosting a public demo is described in `docs/DEPLOYMENT.md`.

### Plain Python (Python 3.11 or newer)
```bash
pip install -r requirements.txt
python -m pytest
PYTHONPATH=src uvicorn finsight.api.main:app --port 8000
PYTHONPATH=src streamlit run src/finsight/ui/streamlit_app.py
```

## Project layout

```text
config/                 settings, the list of reports, where each statement figure is printed
src/finsight/
  ingestion/            PDF loading, text repair, chunking, quality report
  retrieval/            BM25, rank fusion, reranker, the searcher used by the agent
  financials/           statement extractor and SQLite store
  agent/                LangGraph graph, tools, prompts, checks, Gemini client
  evaluation/           retrieval and answer scoring
  api/                  FastAPI app and start-up (restores the index from the cache)
  ui/                   Streamlit app (a thin client of the API), its style and artwork (assets/)
tests/                  pytest tests (no API key or PDFs needed)
tools/                  capture_screenshots.py (README pictures from the running app)
eval/questions.jsonl    the 28 test questions with expected answers and pages
notebooks/              Colab notebooks 01 to 07
docs/                   stage guides, deployment guide and screenshots (docs/images)
Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## Limitations

- Four companies and one year; adding a report means adding it to `config/documents.toml` and
  `config/financials.toml` and running ingestion.
- The test set has 28 questions written by me, not yet reviewed a second time.
- On a free Gemini key only the flash-lite models had quota, and requests can be slowed by rate limits.
- One known search miss: the Wipro employee count (WIP-03) is not found by any search method.

## Data

The annual reports are public documents from each company's investor relations page. They are not stored in this
repository.
