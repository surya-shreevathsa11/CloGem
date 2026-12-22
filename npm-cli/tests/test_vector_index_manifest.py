import json
from pathlib import Path
import types

from clogem.context.vector_index import VectorIndex, VectorIndexConfig


def test_vector_manifest_detects_changes(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    f = repo / "a.py"
    f.write_text("print('a')\n", encoding="utf-8")

    cfg = VectorIndexConfig(enabled=True, index_dir=str(repo / ".vec"))
    idx = VectorIndex(str(repo), cfg)

    # no manifest => stale
    assert idx._index_is_stale() is True

    cur = idx._current_manifest()
    assert set(cur["a.py"]) == {"h", "m", "s"}
    idx._save_manifest(cur)
    assert idx._index_is_stale() is False

    f.write_text("print('b')\n", encoding="utf-8")
    assert idx._index_is_stale() is True


def test_vector_manifest_roundtrip(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = VectorIndexConfig(enabled=True, index_dir=str(repo / ".vec"))
    idx = VectorIndex(str(repo), cfg)
    data = {"x.py": {"h": "abc", "m": 1, "s": 2}}
    idx._save_manifest(data)
    got = idx._load_manifest()
    assert got["files"] == data
    assert got["schema"] == 2
    assert got["model"] == cfg.model_name
    assert idx._load_manifest() is not None
    (repo / ".vec" / "manifest.json").write_text("nope")
    assert idx._load_manifest() is None


def test_build_or_load_skips_stale_check_within_throttle_window(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = VectorIndexConfig(enabled=True, index_dir=str(repo / ".vec"))
    idx = VectorIndex(str(repo), cfg)

    calls = {"stale": 0, "open": 0}
    monkeypatch.setattr(idx, "is_available", lambda: True)
    monkeypatch.setattr(idx, "_model_cached", lambda: True)

    def fake_refresh():
        calls["stale"] += 1
        calls["open"] += 1
        idx._cached_table = {"name": "code_chunks"}
        idx._last_refresh_check_at = __import__("clogem.context.vector_index", fromlist=["time"]).time.monotonic()
        return False

    t = {"now": 100.0}
    monkeypatch.setattr("clogem.context.vector_index.time.monotonic", lambda: t["now"])
    monkeypatch.setattr(idx, "refresh", fake_refresh)

    first = idx.build_or_load()
    second = idx.build_or_load()
    assert first == {"name": "code_chunks"}
    assert second == {"name": "code_chunks"}
    assert calls == {"stale": 1, "open": 1}

    t["now"] = 106.0
    third = idx.build_or_load()
    assert third == {"name": "code_chunks"}
    assert calls == {"stale": 2, "open": 2}


def test_build_or_load_reuses_cached_table(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = VectorIndexConfig(enabled=True, index_dir=str(repo / ".vec"))
    idx = VectorIndex(str(repo), cfg)

    monkeypatch.setattr(idx, "is_available", lambda: True)
    monkeypatch.setattr(idx, "_model_cached", lambda: True)
    opens = {"count": 0}

    def fake_refresh():
        opens["count"] += 1
        idx._cached_table = {"name": "code_chunks"}
        idx._last_refresh_check_at = __import__("clogem.context.vector_index", fromlist=["time"]).time.monotonic()
        return False

    monkeypatch.setattr(idx, "refresh", fake_refresh)

    first = idx.build_or_load()
    second = idx.build_or_load()
    assert first == {"name": "code_chunks"}
    assert second == first
    assert opens["count"] == 1

