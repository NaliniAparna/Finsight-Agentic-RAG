"""Shared test helpers.

FakeEmbedder gives each text a fixed random vector, so tests never download a model.
make_pdf builds small PDFs on the fly, so tests do not depend on real annual reports.
"""

import hashlib
import shutil
from pathlib import Path

import numpy as np
import pymupdf
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]

TEST_DOCUMENTS = "".join(
    f'[[documents]]\ncompany = "{c}"\nfiscal_year = "2024-25"\nfile = "{c}_Annual_Report_2024_25.pdf"\n\n'
    for c in ("Infosys", "TCS", "Wipro", "HCLTech")
)


class FakeEmbedder:
    name = "fake-embedder"

    def __init__(self, dim: int = 16):
        self.dim = dim
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        rows = []
        for t in texts:
            seed = int(hashlib.sha256(t.encode()).hexdigest()[:8], 16)
            v = np.random.default_rng(seed).normal(size=self.dim)
            rows.append(v / np.linalg.norm(v))
        return np.asarray(rows, dtype=np.float32)


def make_pdf(path: Path, pages: list[str]) -> Path:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 800), text, fontsize=9)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture(autouse=True)
def isolate_from_real_project(monkeypatch):
    """Tests must never touch the real project folders.

    Colab sets FINSIGHT_HOME and FINSIGHT_CHROMA_DIR for the real run. Without this fixture,
    the tests' fake 16-number vectors were written into the real vector index (found in Colab run 2).
    """
    monkeypatch.delenv("FINSIGHT_HOME", raising=False)
    monkeypatch.delenv("FINSIGHT_CHROMA_DIR", raising=False)


@pytest.fixture
def project(tmp_path):
    """A throw-away copy of the project config with an empty data_raw folder."""
    shutil.copytree(PROJECT_ROOT / "config", tmp_path / "config")
    # Tests use their own fixed document list, so renaming real PDFs never breaks them.
    (tmp_path / "config" / "documents.toml").write_text(TEST_DOCUMENTS)
    (tmp_path / "data_raw").mkdir()
    return tmp_path


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()
