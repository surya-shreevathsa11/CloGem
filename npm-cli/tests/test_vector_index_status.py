from __future__ import annotations

import json
import os
import time
from pathlib import Path


import pytest


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_HOME", str(tmp_path / "clogem-home"))


def _index_dir(repo):
    from clogem.core.paths import repo_state_dir

    return repo_state_dir(repo) / "vector_db"


def test_get_index_status_no_index(tmp_path):
    from clogem.context.vector_index import get_index_status

    status = get_index_status(str(tmp_path))
    assert isinstance(status, dict)
    assert "index_exists" in status
    assert status["index_exists"] is False
    assert "deps_available" in status
    assert "manifest_file_count" in status
    assert status["manifest_file_count"] == 0


def test_get_index_status_with_manifest(tmp_path):
    from clogem.context.vector_index import get_index_status

    index_dir = _index_dir(tmp_path)
    index_dir.mkdir(parents=True)
    manifest = {
        "schema": 2,
        "files": {"file1.py": {"h": "abc"}, "file2.py": {"h": "def"}},
    }
    (index_dir / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )

    status = get_index_status(str(tmp_path))
    assert status["index_exists"] is True
    assert status["manifest_file_count"] == 2
    assert status["manifest_mtime"] is not None
    assert status["index_dir"] == str(index_dir)


def test_get_index_status_bad_manifest(tmp_path):
    from clogem.context.vector_index import get_index_status

    index_dir = _index_dir(tmp_path)
    index_dir.mkdir(parents=True)
    (index_dir / "manifest.json").write_text("not json", encoding="utf-8")

    status = get_index_status(str(tmp_path))
    assert status["index_exists"] is True
    assert status["manifest_file_count"] == 0  # parse failed


def test_get_index_status_deps_field(tmp_path):
    from clogem.context.vector_index import get_index_status

    status = get_index_status(str(tmp_path))
    assert isinstance(status["deps_available"], bool)
    assert isinstance(status.get("deps_error", ""), str)


def test_warm_vector_index_no_deps_does_not_raise(tmp_path):
    """warm_vector_index should silently fail when deps are unavailable."""
    from clogem.context.vector_index import warm_vector_index

    # Should not raise even if lancedb/sentence-transformers are missing
    warm_vector_index(str(tmp_path))


def test_get_index_status_new_keys_and_reason(tmp_path, monkeypatch):
    import clogem.context.vector_index as vi

    monkeypatch.setattr(vi, "_hf_model_cached", lambda name, rev: False)
    status = vi.get_index_status(str(tmp_path))
    assert status["model"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert status["model_revision"]
    assert status["schema"] == 2
    assert status["model_available"] is False
    assert isinstance(status["reason"], str) and status["reason"]
    assert not str(tmp_path / ".clogem") in status["index_dir"]


def test_get_index_status_no_reason_when_fine(tmp_path, monkeypatch):
    import sys
    import types

    import clogem.context.vector_index as vi

    monkeypatch.setattr(vi, "_hf_model_cached", lambda name, rev: True)
    monkeypatch.setitem(sys.modules, "lancedb", types.SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        types.SimpleNamespace(SentenceTransformer=object),
    )
    status = vi.get_index_status(str(tmp_path))
    assert status["model_available"] is True
    assert status["reason"] == ""
