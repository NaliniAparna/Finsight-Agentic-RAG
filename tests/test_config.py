from pathlib import Path

import pytest

from finsight.config import find_project_root, load_settings


def test_settings_load_from_project(project):
    s = load_settings(project)
    assert s.chunk_size == 1000 and s.chunk_overlap == 200
    assert s.raw_dir == project / "data_raw"
    assert [d.company for d in s.documents()] == ["Infosys", "TCS", "Wipro", "HCLTech"]


def test_finsight_home_env(project, monkeypatch):
    monkeypatch.setenv("FINSIGHT_HOME", str(project))
    assert find_project_root() == project.resolve()


def test_bad_overlap_rejected(project):
    path = project / "config" / "settings.toml"
    path.write_text(path.read_text().replace("chunk_overlap = 200", "chunk_overlap = 1000"))
    with pytest.raises(ValueError, match="chunk_overlap"):
        load_settings(project)


def test_document_entry_missing_field(project):
    (project / "config" / "documents.toml").write_text('[[documents]]\ncompany = "X"\n')
    with pytest.raises(ValueError, match="fiscal_year"):
        load_settings(project).documents()


def test_chroma_dir_override(project, monkeypatch, tmp_path):
    monkeypatch.setenv("FINSIGHT_CHROMA_DIR", str(tmp_path / "local_index"))
    assert load_settings(project).chroma_dir == tmp_path / "local_index"


def test_real_document_list_settings():
    """The project's own documents.toml: only TCS needs the inhibit-spaces option (checked in Colab, notebook 02 Step 4)."""
    root = Path(__file__).resolve().parents[1]
    flags = {d.company: d.inhibit_spaces for d in load_settings(root).documents()}
    assert flags == {"Infosys": False, "TCS": True, "Wipro": False, "HCLTech": False}
