# FinSight AI: one image for the API and the web app.
#   docker compose up --build        (API on :8000, web app on :8501; see docker-compose.yml)
# The image holds the code and the two small models; the data comes from data_processed/
# (mounted by docker compose, or copied in for a Hugging Face Space). No PDF is needed at run time:
# the vector index is restored from the cached embeddings when the API starts.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface \
    PYTHONPATH=/app/src \
    FINSIGHT_HOME=/app \
    FINSIGHT_CHROMA_DIR=/tmp/finsight_chroma

WORKDIR /app

# CPU-only PyTorch first (the default wheel bundles GPU libraries and is several GB larger).
COPY requirements.txt .
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt

# Download the embedding model and the reranker at build time, so the container starts without fetching them.
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"

# Code, settings and the test questions (plus data_processed/ if it is present; see .dockerignore).
COPY . .
RUN chmod +x docker/start.sh \
 && useradd --create-home --uid 1000 appuser \
 && chown -R appuser /app
USER appuser

EXPOSE 8000 8501
# FINSIGHT_MODE: api, ui, or all (both in one container, for a single-container host such as a Hugging Face Space).
ENV FINSIGHT_MODE=all
CMD ["docker/start.sh"]
