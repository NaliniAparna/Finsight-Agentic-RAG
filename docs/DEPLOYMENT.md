# Stage 7: Docker, CI and a public demo

This guide explains the deployment files and how to put FinSight AI online. The Docker image has not been
built and run end to end yet, so each step says what to expect and how to check it.

## 1. What changed in the code

**The index no longer needs the PDFs.** When the API starts with an empty vector index, it now fills it from
`data_processed/` alone: the `*_chunks.jsonl` files and the cached embeddings (`*_embeddings.npy` and `.json`).
Before using a cache it checks that the chunk IDs and a hash of the chunk text match exactly, and that the cache was
made with the embedding model in `config/settings.toml`. If anything does not match, it falls back to ingesting the
PDFs as before. This is what makes a small deployment possible: the server needs about 25 MB of processed data,
not 4 annual reports.

- Code: `restore_index_from_cache()` in `src/finsight/ingestion/pipeline.py`, used by `src/finsight/api/services.py`.
- Test: `test_restore_index_from_cache` deletes the PDFs, restores the index, and checks that a changed cache is refused.
- Checked with the real chunks of all four reports: 7,093 records restored with no PDF present,
  `/health` and `/search` answered.

**Model order.** `config/settings.toml` now tries `gemini-3.5-flash-lite` first. On the project's free key the two
flash models always refused with 429, and testing them first cost about 40 seconds at every start.

## 2. The new files

| File | What it does |
|---|---|
| `Dockerfile` | One image for the API and the web app: Python 3.12, CPU-only PyTorch (much smaller than the GPU build), the project's requirements, and the two small models downloaded at build time so the container starts without internet access to Hugging Face. Runs as a normal user, not root. |
| `docker/start.sh` | Starts the API (`FINSIGHT_MODE=api`), the web app (`ui`), or both in one container (`all`, for hosts that run a single container). |
| `docker-compose.yml` | Runs the API and the web app as two services on your computer. Reads `GEMINI_API_KEY` from `.env`; mounts `data_processed/`. The web app waits until the API's health check passes. |
| `.dockerignore` | Keeps `.env`, the PDFs, notebooks, the local index and caches out of the image. |
| `.github/workflows/ci.yml` | On every push to GitHub: lint (pyflakes), the full test suite, and a Docker build. No secrets are needed. |

## 3. Run it on your own computer

1. Install Docker Desktop.
2. Put the project folder on your computer, with `data_processed/` copied from the Drive folder
   (the chunks, pages and embeddings files and `financials.db`; the `chroma_db` and `eval` folders are not needed).
3. In the project folder: copy `.env.example` to `.env` and write your key after `GEMINI_API_KEY=`.
4. Run `docker compose up --build`. The first build downloads PyTorch and the models and takes several minutes.
5. Open http://localhost:8000/docs (API) and http://localhost:8501 (web app).

**Expected:** the API log shows the index being restored and then a chosen Gemini model; `/health` reports
7,093 records and `agent_ready: true`.

## 4. A public demo: two options

### Option A: Hugging Face Spaces (free, set up once, then automatic)
A GitHub Actions workflow (`.github/workflows/deploy-space.yml`, script `tools/deploy_space.py`) publishes the app to a
Docker Space after every push to `main` once the tests pass. It creates the Space if needed, uploads only what the app
needs (code, settings, Dockerfile, `data_processed/`), and writes the Space's own README with `sdk: docker` and `app_port: 8501`.

One-time setup:
1. Create a free account at https://huggingface.co/join.
2. Hugging Face > Settings > Access Tokens > Create new token, type **Write**. Copy it (it is shown once).
3. GitHub repository > Settings > Secrets and variables > Actions > New repository secret:
   - `HF_TOKEN` = the Hugging Face token
   - `GEMINI_API_KEY` = your Gemini key (use a free-tier key without billing, so a public demo can never cost money)
4. GitHub > Actions > "deploy demo" > Run workflow (or push any change). The log ends with the Space link,
   `https://huggingface.co/spaces/<your-username>/finsight-ai`.
5. The first build takes about 10 minutes. Then open the link: the page shows "starting up" for about a minute, then works.

Never put a token or key in a file or in the README; only in GitHub or Hugging Face secrets.

### Option B: AWS EC2 (matches the AWS certifications)
1. Launch an Ubuntu instance with at least 4 GB of memory (for example t3.medium; this is not free tier).
2. Security group: allow port 22 from your IP only, and port 8501 (and 8000 if you want the API docs public).
3. Install Docker and the compose plugin, copy the project and `data_processed/` to the instance, create `.env` with the key.
4. Run `docker compose up -d --build`. The app is at `http://<public IP>:8501`.
5. Stop the instance when you are not demonstrating it, so it does not keep costing money.

### Things to know before making it public
- Every question asked on a public demo uses **your** Gemini quota. On a free key the demo will slow down or refuse
  when the limit is reached. Keep the Space private until an interview, or share the link only with recruiters.
- The demo answers only from the four FY 2024-25 reports.

## 5. GitHub

The GitHub repository `NaliniAparna/Finsight-AI-Agentic-RAG-Financial-Analyst` holds the older version. To publish v2:
push this folder to it (or to a new repository). The workflow in `.github/workflows/ci.yml` then runs automatically and
the Actions tab shows whether the tests pass. `.gitignore` keeps out `.env`, the PDFs and `data_processed/`.
Before pushing, check that no file contains a key (search the folder for `AIza`, the start of every Gemini key).

## 6. Not tested yet

- `docker build` and `docker compose up` on a real machine (the GitHub Actions workflow builds the image on every push).
- The GitHub Actions workflow (runs only on GitHub).
- A Hugging Face Space or EC2 deployment.
