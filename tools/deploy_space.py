"""Publish this repository to a Hugging Face Space (the public demo).

Run by .github/workflows/deploy-space.yml on every push to main. It needs:
  HF_TOKEN         a Hugging Face access token with write permission (GitHub secret)
  GEMINI_API_KEY   optional; if given, it is stored as a secret of the Space (GitHub secret)
  HF_SPACE         optional, e.g. "your-name/finsight-ai"; default: <token owner>/finsight-ai

The Space is created if it does not exist (Docker Space, free CPU). Only what the app needs is uploaded:
code, settings, the Dockerfile and the processed data (no notebooks, tests, PDFs or Git history).
The Space gets its own README with the settings block Hugging Face reads (sdk: docker, app_port: 8501).

Local check without uploading:  python tools/deploy_space.py --dry-run
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ["Dockerfile", ".dockerignore", "requirements.txt", "pyproject.toml", "config", "src", "docker",
           ".streamlit", "eval", "data_processed"]
DATA_PATTERNS = ["*_chunks.jsonl", "*_embeddings.npy", "*_embeddings.json", "financials.db"]
GITHUB_URL = "https://github.com/NaliniAparna/FinSight-AI"

SPACE_README = """---
title: FinSight AI
emoji: 📊
colorFrom: blue
colorTo: green
sdk: docker
app_port: 8501
pinned: false
short_description: Q&A over Indian IT annual reports, with page citations
---

# FinSight AI

Ask questions about the FY 2024-25 annual reports of Infosys, TCS, Wipro and HCLTech. Every answer cites the report
page it came from, and the assistant says when the reports do not contain the answer.

The first visit after a quiet period can take a minute or two while the Space wakes up.

Code, tests and results: {github}
"""


def stage(target: Path) -> list[str]:
    """Copy what the Space needs into target and return the relative paths."""
    for name in INCLUDE:
        src = ROOT / name
        if not src.exists():
            continue
        if name == "data_processed":
            (target / name).mkdir()
            for pattern in DATA_PATTERNS:
                for f in src.glob(pattern):
                    shutil.copy2(f, target / name / f.name)
        elif src.is_dir():
            shutil.copytree(src, target / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, target / name)
    (target / "README.md").write_text(SPACE_README.format(github=GITHUB_URL), encoding="utf-8")
    files = sorted(str(p.relative_to(target)) for p in target.rglob("*") if p.is_file())
    missing = [p for p in DATA_PATTERNS if not list((target / "data_processed").glob(p))]
    if missing:
        sys.exit(f"data_processed is incomplete (missing {', '.join(missing)}); the demo would have no data.")
    return files


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="only list what would be uploaded")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        files = stage(Path(tmp))
        size = sum((Path(tmp) / f).stat().st_size for f in files) / 1e6
        print(f"{len(files)} files, {size:.1f} MB")
        if args.dry_run:
            for f in files:
                print("  " + f)
            return

        token = os.getenv("HF_TOKEN", "").strip()
        if not token:
            print("HF_TOKEN is not set: skipping the deployment (add it under Settings > Secrets and variables > Actions).")
            return
        from huggingface_hub import HfApi

        api = HfApi(token=token)
        space = os.getenv("HF_SPACE", "").strip() or f"{api.whoami()['name']}/finsight-ai"
        api.create_repo(space, repo_type="space", space_sdk="docker", exist_ok=True)
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if gemini_key:
            api.add_space_secret(space, "GEMINI_API_KEY", gemini_key)
            print("GEMINI_API_KEY stored as a Space secret")
        api.upload_folder(repo_id=space, repo_type="space", folder_path=tmp,
                          commit_message=f"Deploy from GitHub {os.getenv('GITHUB_SHA', 'local')[:7]}")
        print(f"Deployed: https://huggingface.co/spaces/{space}")


if __name__ == "__main__":
    main()
