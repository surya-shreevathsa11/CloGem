from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

import pytest

import clogem.context.vector_index as vi
from clogem.core.paths import repo_state_dir
from clogem.context.vector_index import VectorIndex, VectorIndexConfig


class FakeEmbedder:
    def __init__(self):
        self.calls = []

    def encode(self, data, **kw):
        self.calls.append((data, kw))
        if isinstance(data, str):
            return self._vec(data)
        return [self._vec(d) for d in data]

    @staticmethod
    def _vec(text):
        h = hashlib.sha256(text.encode()).digest()
        return [b / 255.0 for b in h[:4]]

    @property
    def embedded_texts(self):
        out = []
        for data, _ in self.calls:
            out.extend([data] if isinstance(data, str) else data)
        return out


class FakeTable:
    def __init__(self, rows):
        self.rows = list(rows)
        self.deletes = []

    def add(self, rows):
        self.rows.extend(rows)

    def delete(self, where):
        self.deletes.append(where)
        paths = {
            m.replace("''", "'")
            for m in re.findall(r"'((?:[^']|'')*)'", where)
        }
        self.rows = [r for r in self.rows if r["path"] not in paths]

    def search(self, vec):
        outer = self

        class _Q:
            def limit(self, n):
                self.n = n
                return self

            def to_list(self):
                return outer.rows[: self.n]

        return _Q()


class FakeConn:
    def __init__(self):
        self.tables = {}
        self.created = 0

    def table_names(self):
        return list(self.tables)

    def open_table(self, name):
        return self.tables[name]

    def create_table(self, name, data=None):
        self.created += 1
        self.tables[name] = FakeTable(data or [])
        return self.tables[name]

    def drop_table(self, name):
        self.tables.pop(name, None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(vi, "_REBUILT_INDEX_DIRS", set())
    repo = tmp_path / "repo"
    repo.mkdir()
    emb = FakeEmbedder()
    conn = FakeConn()
    monkeypatch.setattr(vi, "_create_embedder", lambda name, rev: emb)
    monkeypatch.setattr(vi, "_EMBEDDER_CACHE", {})
    monkeypatch.setattr(vi.VectorIndex, "is_available", lambda self: True)
    monkeypatch.setattr(vi.VectorIndex, "_model_cached", lambda self: True)
    monkeypatch.setattr(vi.VectorIndex, "_connect", lambda self: conn)
    return repo, emb, conn


def make(repo, **kw):
    kw.setdefault("enabled", True)
    return VectorIndex(str(repo), VectorIndexConfig(**kw))


def test_index_dir_is_in_state_dir(env):
    repo, _, _ = env
    idx = make(repo)
    assert idx.index_dir == str(repo_state_dir(repo) / "vector_db")
    assert make(repo, index_dir="/x/y").index_dir == "/x/y"


def test_first_build_embeds_all_second_run_nothing(env):
    repo, emb, conn = env
    (repo / "a.py").write_text("print('a')\n")
    (repo / "b.py").write_text("print('b')\n")
    idx = make(repo)
    assert idx.refresh() is True, idx.last_reason
    assert len(emb.embedded_texts) == 2
    assert {r["path"] for r in conn.tables["code_chunks"].rows} == {"a.py", "b.py"}
    emb.calls.clear()
    idx2 = make(repo)
    assert idx2.refresh() is False
    assert emb.calls == []
    assert conn.created == 1


def test_batch_encode_args(env):
    repo, emb, _ = env
    (repo / "a.py").write_text("x\n\ny\n")
    make(repo, max_chunk_chars=2).refresh()
    data, kw = emb.calls[0]
    assert isinstance(data, list) and len(data) >= 2
    assert kw == {
        "batch_size": 32,
        "convert_to_numpy": True,
        "normalize_embeddings": True,
    }


def test_edit_one_file_reembeds_only_it(env):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    (repo / "b.py").write_text("two\n")
    make(repo).refresh()
    emb.calls.clear()
    (repo / "a.py").write_text("one changed!\n")
    assert make(repo).refresh() is True
    assert emb.embedded_texts == ["one changed!"]
    rows = conn.tables["code_chunks"].rows
    assert sorted((r["path"], r["text"]) for r in rows) == [
        ("a.py", "one changed!"),
        ("b.py", "two"),
    ]
    assert conn.created == 1


def test_deleted_file_rows_removed(env):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    (repo / "b.py").write_text("two\n")
    make(repo).refresh()
    emb.calls.clear()
    (repo / "b.py").unlink()
    assert make(repo).refresh() is True
    assert emb.calls == []
    assert {r["path"] for r in conn.tables["code_chunks"].rows} == {"a.py"}


def test_delete_escapes_quotes(env):
    repo, _, conn = env
    (repo / "it's.py").write_text("one\n")
    make(repo).refresh()
    (repo / "it's.py").write_text("two\n")
    make(repo).refresh()
    assert "'it''s.py'" in conn.tables["code_chunks"].deletes[0]
    assert [r["text"] for r in conn.tables["code_chunks"].rows] == ["two"]


def test_touch_without_content_change_does_not_reembed(env):
    repo, emb, _ = env
    f = repo / "a.py"
    f.write_text("same\n")
    make(repo).refresh()
    emb.calls.clear()
    f.write_text("same\n")
    import os

    os.utime(f, ns=(1, 1))
    assert make(repo).refresh() is False
    assert emb.calls == []


def test_stat_shortcircuit_skips_hashing(env, monkeypatch):
    repo, _, _ = env
    (repo / "a.py").write_text("same\n")
    idx = make(repo)
    idx.refresh()
    monkeypatch.setattr(
        VectorIndex, "_file_hash", lambda self, p: pytest.fail("hashed")
    )
    assert make(repo).refresh() is False


def test_clogem_and_sensitive_files_not_indexed(env):
    repo, _, conn = env
    (repo / ".clogem").mkdir()
    (repo / ".clogem" / "manifest.json").write_text('{"a": 1}')
    (repo / "credentials.json").write_text('{"k": "v"}')
    (repo / ".env").write_text("A=1")
    (repo / "ok.py").write_text("print(1)\n")
    make(repo).refresh()
    assert {r["path"] for r in conn.tables["code_chunks"].rows} == {"ok.py"}


@pytest.mark.parametrize(
    "change",
    [
        {"model_name": "other/model"},
        {"model_revision": "deadbeef"},
        {"max_chunk_chars": 100},
        {"include_exts": (".py",)},
    ],
)
def test_config_change_triggers_rebuild(env, change):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    make(repo).refresh()
    assert conn.created == 1
    assert make(repo, **change).refresh() is True
    assert conn.created == 2


def test_corrupt_manifest_triggers_rebuild(env):
    repo, _, conn = env
    (repo / "a.py").write_text("one\n")
    idx = make(repo)
    idx.refresh()
    Path(idx._manifest_path()).write_text("{not json")
    assert make(repo).refresh() is True
    assert conn.created == 2
    assert json.loads(Path(idx._manifest_path()).read_text())["schema"] == 2


def test_missing_table_triggers_rebuild(env):
    repo, _, conn = env
    (repo / "a.py").write_text("one\n")
    make(repo).refresh()
    conn.tables.clear()
    assert make(repo).refresh() is True
    assert conn.created == 2


def test_manifest_shape(env):
    repo, _, _ = env
    (repo / "a.py").write_text("one\n")
    idx = make(repo)
    idx.refresh()
    m = json.loads(Path(idx._manifest_path()).read_text())
    assert m["schema"] == 2
    assert m["model"] == idx.config.model_name
    assert m["model_revision"] == idx.config.model_revision
    assert m["chunk_chars"] == 2500
    assert ".py" in m["exts"]
    assert "clogem_version" in m
    assert set(m["files"]["a.py"]) == {"h", "m", "s"}


def test_empty_repo_no_table_no_crash(env):
    repo, emb, conn = env
    idx = make(repo)
    assert idx.refresh() is False
    assert conn.tables == {}
    assert idx.build_or_load() is None
    assert idx.query("anything") == []


def test_rebuild_flag_rebuilds_once_per_process(env):
    repo, _, conn = env
    (repo / "a.py").write_text("one\n")
    make(repo, rebuild=True).refresh()
    make(repo, rebuild=True).refresh()
    assert conn.created == 1


def test_query_returns_rows(env):
    repo, _, _ = env
    (repo / "a.py").write_text("one\n")
    rows = make(repo).query("find one")
    assert rows and rows[0]["path"] == "a.py"


def test_warm_vector_index_builds_then_reuses(env):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    vi.warm_vector_index(str(repo))
    assert conn.created == 1
    emb.calls.clear()
    vi.warm_vector_index(str(repo))
    assert emb.calls == []


def test_model_not_cached_without_allow_download(env, monkeypatch):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    monkeypatch.setattr(vi.VectorIndex, "_model_cached", lambda self: False)
    made = []
    monkeypatch.setattr(vi, "_create_embedder", lambda n, r: made.append(1))
    idx = make(repo)
    assert idx.query("one") == []
    assert "CLOGEM_VECTOR_ALLOW_DOWNLOAD=1" in idx.last_reason
    assert "clogem install vector" in idx.last_reason
    assert made == []
    assert conn.tables == {}


def test_allow_download_loads_model(env, monkeypatch):
    repo, _, _ = env
    (repo / "a.py").write_text("one\n")
    monkeypatch.setattr(vi.VectorIndex, "_model_cached", lambda self: False)
    idx = make(repo, allow_download=True)
    assert idx.query("one")
    assert idx.last_reason == ""


def test_embedder_failure_sets_reason_never_raises(env, monkeypatch):
    repo, _, _ = env
    (repo / "a.py").write_text("one\n")

    def boom(n, r):
        raise OSError("offline mode enabled")

    monkeypatch.setattr(vi, "_create_embedder", boom)
    idx = make(repo, allow_download=True)
    assert idx.query("one") == []
    assert "offline mode enabled" in idx.last_reason


def test_deps_missing_reason(env, monkeypatch):
    repo, _, _ = env
    monkeypatch.setattr(vi.VectorIndex, "is_available", lambda self: False)
    idx = make(repo)
    assert idx.query("x") == []
    assert "pip install" in idx.last_reason


def test_concurrent_builders_serialised_by_lock(env, monkeypatch):
    repo, emb, conn = env
    (repo / "a.py").write_text("one\n")
    active = {"n": 0, "max": 0}
    guard = threading.Lock()
    orig = VectorIndex._refresh_locked

    def slow(self):
        with guard:
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
        time.sleep(0.1)
        try:
            return orig(self)
        finally:
            with guard:
                active["n"] -= 1

    monkeypatch.setattr(VectorIndex, "_refresh_locked", slow)
    results = []
    ts = [
        threading.Thread(target=lambda: results.append(make(repo).refresh()))
        for _ in range(3)
    ]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert active["max"] == 1
    assert sorted(results) == [False, False, True]
    assert conn.created == 1


import os
import sys


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_symlink_escape_not_indexed_or_iterated(env, tmp_path):
    repo, emb, _ = env
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("SECRET_VALUE = 1\n")
    (outside / "d.py").write_text("DIR_SECRET = 1\n")
    (repo / "ok.py").write_text("ok = 1\n")
    (repo / "creds.py").symlink_to(outside / "secret.py")
    (repo / "linked").symlink_to(outside, target_is_directory=True)
    listed = [
        os.path.relpath(p, repo)
        for p in vi._iter_source_files(str(repo), include_exts=[".py"])
    ]
    assert listed == ["ok.py"]
    make(repo).query("anything")
    joined = "\n".join(emb.embedded_texts)
    assert "SECRET_VALUE" not in joined and "DIR_SECRET" not in joined


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_query_drops_rows_with_escaping_paths(env, tmp_path):
    repo, _, conn = env
    (repo / "a.py").write_text("one\n")
    outside = tmp_path / "outside.py"
    outside.write_text("secret\n")
    (repo / "esc.py").symlink_to(outside)
    idx = make(repo)
    idx.query("x")
    table = next(iter(conn.tables.values()))
    table.rows.append({"path": "../outside.py", "text": "secret"})
    table.rows.append({"path": "esc.py", "text": "secret"})
    table.rows.append({"path": "/etc/passwd", "text": "secret"})
    paths = [r["path"] for r in idx.query("x")]
    assert paths == ["a.py"]


def test_ignored_and_sensitive_files_never_reach_manifest_or_embedder(env):
    repo, emb, _ = env
    (repo / ".clogemignore").write_text("private/\n*.gen.py\n", encoding="utf-8")
    (repo / "private").mkdir()
    (repo / "private" / "p.py").write_text("IGNORED_DIR_MARK = 1\n")
    (repo / "x.gen.py").write_text("IGNORED_GLOB_MARK = 1\n")
    (repo / ".env").write_text("SENSITIVE_MARK=1\n")
    (repo / "credentials.json").write_text('{"SENSITIVE_MARK2": 1}')
    (repo / "ok.py").write_text("ok = 1\n")
    idx = make(repo)
    assert sorted(idx._current_manifest()) == ["ok.py"]
    idx.query("anything")
    joined = "\n".join(emb.embedded_texts)
    assert "MARK" not in joined
