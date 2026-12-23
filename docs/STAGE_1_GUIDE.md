# Stage 1 guide: what each file does and why

This guide explains Stage 1 in simple steps, so you can run it and explain it in an interview.

## The big idea

In the old project, the logic lived inside notebooks and a few numbers were typed into the code
(1701 records, page 369, page 283). Stage 1 moves the logic into a small Python package with one settings file.
The notebook now only *runs* the package. This is how real teams work: code in modules, notebooks for experiments.

## How the pieces connect

```text
config/settings.toml + config/documents.toml
          |
          v
config.py  ->  pipeline.py  ->  pdf_loader.py  ->  chunker.py  ->  embeddings.py  ->  vector_store.py
                    ^
                ingest.py (the command you run)
```

## File by file

### config/settings.toml
**What it is:** every setting in one place: folders, chunk size (1,000), overlap (200), the embedding model, the ChromaDB collection name.
**Why:** to try a chunk size of 500 in Stage 4, you change one line here; no code changes.

### config/documents.toml
**What it is:** the list of annual reports: company, fiscal year and file name.
**Why:** adding a company means adding three lines here and uploading its PDF. A PDF that is not uploaded yet is reported as "missing" and skipped.

### src/finsight/config.py
**What it does:** reads the two settings files and checks them. For example, it refuses an overlap bigger than the chunk size.
**Key idea:** `find_project_root()` finds the project folder by looking for `config/settings.toml`, so the code works in Colab, on a laptop or in Docker without changing paths.

### src/finsight/logging_setup.py
**What it does:** sets up logging. Each line shows the time, the level (INFO, WARNING, ERROR) and the module name.
**Why:** `print()` cannot be switched off, filtered or sent to a monitoring tool. Logging can.

### src/finsight/ingestion/pdf_loader.py
**What it does:** opens a PDF with PyMuPDF and returns one record per page: company, year, file name, PDF page, printed page, character count and text.
**New in v2:** the printed page number. In the Infosys report, PDF page 283 is printed page 311. Citing both avoids confusing a reader who has a printed copy.
**How the printed page is found:** it looks for a line holding only a number near the top or bottom of the page. It found the number on 345 of 369 Infosys pages; when nothing is found it stores `None` rather than guessing.

### src/finsight/ingestion/chunker.py
**What it does:** cuts each page into windows of 1,000 characters. Each window starts 800 characters after the previous one, so neighbours share 200 characters.
**Why page by page:** a chunk never crosses a page boundary, so every chunk has exactly one page to cite.
**Chunk ID:** `infosys_fy25_p283_c1600` means Infosys, FY2025, PDF page 283, starting at character 1600.
**Proof it matches the old project:** with the default settings it produces the same 1,701 chunks with the same IDs (checked by `tests/test_infosys_regression.py`).

### src/finsight/embeddings.py
**What it does:** wraps the Sentence Transformers model. The model loads only the first time it is used.
**Why the wrapper:** the rest of the code only needs `encode(texts)`. Tests pass in a tiny fake embedder, and Stage 4 can swap in another model without touching the pipeline.

### src/finsight/vector_store.py
**What it does:** opens the ChromaDB collection and stores one document's chunks.
**Fixed from v1:** v1 refused to start unless there were exactly 1,701 records, which blocked adding TCS. Now each PDF is replaced as a unit: old chunks of that PDF are deleted, new ones are added, and the stored count is checked for that PDF only. Running ingestion twice never creates duplicates.

**Where the index lives in Colab:** on Colab's local disk (`/content/finsight_chroma`), not on Google Drive.
In the first Colab run, the index stored on Drive gave the error "Error finding id": the record count was right (1,701)
but the search index files were not usable. ChromaDB's index files are not reliable on a Drive mount. Drive now keeps only
the PDFs and the saved embeddings; the index is rebuilt from the saved embeddings in a few seconds each session.
The notebook sets this with the `FINSIGHT_CHROMA_DIR` environment variable, which `config.py` reads.

### src/finsight/ingestion/pipeline.py
**What it does:** runs the steps for every listed document and returns a report for each (ok, missing or error, with counts).
**Two useful behaviours:**
1. One broken PDF does not stop the others; it is reported as "error" with the reason.
2. Embeddings are saved in `data_processed/` and reused when the chunks and model are unchanged, so a second Colab run takes seconds.

### src/finsight/ingest.py
**What it does:** the command you run.
- `python -m finsight.ingest --skip-embeddings`: only extract and chunk (fast check).
- `python -m finsight.ingest`: full run with embeddings and ChromaDB.
- `python -m finsight.ingest --only Infosys`: one company.

### tests/
| File | What it checks |
|---|---|
| test_config.py | settings load; bad values are rejected; FINSIGHT_HOME works |
| test_ingestion.py | chunk IDs, overlap, short pages skipped, printed page detection, missing PDFs reported |
| test_vector_store.py | two companies stored and filtered by company; a re-run replaces instead of duplicating; cache reuse |
| test_infosys_regression.py | the real Infosys PDF still gives 369 pages, 367 usable, 1,701 chunks, and the cash-flow chunk on PDF page 283 (printed page 311) |

`conftest.py` holds two helpers: a fake embedder (fixed vectors, no download) and a function that builds small test PDFs.

### notebooks/01_ingest_colab.ipynb
Six steps, each with the output you should expect. See the notebook itself.

### Other files
- `requirements.txt`: exact package versions for Stage 1.
- `pyproject.toml`: makes `src/finsight` an installable package and tells pytest where the code is.
- `.env.example`: the names of the secrets the project will need (no real values).
- `.gitignore`: keeps secrets, PDFs and generated files out of Git.

## How to run it

1. Upload the PDFs to `data_raw/` with the exact file names in `config/documents.toml`
   (for example `TCS_Annual_Report_2024_25.pdf`).
2. Open `notebooks/01_ingest_colab.ipynb` in Colab and run the cells in order.
3. Compare each output with the "Expected output" line above the cell.

## What you can say in an interview

- "I separated ingestion into small modules with one settings file, so the pipeline is configurable and testable."
- "Chunks never cross a page, and each chunk stores both the PDF page and the printed page for citations."
- "Ingestion is idempotent: re-running replaces a document's chunks instead of duplicating them, and embeddings are cached."
- "I kept slow, valuable work (embeddings) on persistent storage and the fast, rebuildable part (the vector index) on local disk, after finding that the index broke on a network drive."
- "I wrote a regression test that proves the refactored pipeline reproduces my original 1,701 chunks exactly."
