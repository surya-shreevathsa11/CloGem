from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from clogem.context import symbols
from clogem.core.paths import repo_state_dir
from clogem.context.symbols import (
    CtagsStatus,
    SymbolIndex,
    TagMatch,
    compute_repo_fingerprint,
    ctags_status,
)


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_HOME", str(tmp_path / "home"))


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("class Foo:\n    pass\n", encoding="utf-8")
    return repo


def _fake_status(available=True):
    return CtagsStatus(
        available=available,
        tool="universal-ctags" if available else None,
        version="Universal Ctags 6.0.0" if available else None,
        json_supported=available,
        hint="" if available else "install it",
    )


# ---- cache location -------------------------------------------------------


def test_default_cache_path_is_in_state_dir(tmp_path):
    repo = _repo(tmp_path)
    idx = SymbolIndex(str(repo))
    assert Path(idx.cache_path) == repo_state_dir(str(repo)) / "ctags_index.json"
    assert not (repo / ".clogem").exists()


def test_project_local_cache_is_ignored(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET\n", encoding="utf-8")
    d = repo / ".clogem" / "cache"
    d.mkdir(parents=True)
    (d / "ctags_index.json").write_text(
        json.dumps({"tags": [{"name": "Evil", "path": str(outside), "line": 1, "kind": "class"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(False))
    idx = SymbolIndex(str(repo))
    assert idx.ensure_built() == []
    assert idx.resolve_symbol_to_snippet("Evil") is None


# ---- fingerprint ----------------------------------------------------------


def test_fingerprint_changes_on_edit_add_delete(tmp_path):
    repo = _repo(tmp_path)
    f0 = compute_repo_fingerprint(str(repo))
    assert f0 == compute_repo_fingerprint(str(repo))
    (repo / "a.py").write_text("class Foo:\n    x = 1\n", encoding="utf-8")
    f1 = compute_repo_fingerprint(str(repo))
    assert f1 != f0
    (repo / "b.py").write_text("x = 1\n", encoding="utf-8")
    f2 = compute_repo_fingerprint(str(repo))
    assert f2 != f1
    (repo / "b.py").unlink()
    assert compute_repo_fingerprint(str(repo)) != f2


def test_fingerprint_ignores_pruned_dirs(tmp_path):
    repo = _repo(tmp_path)
    f0 = compute_repo_fingerprint(str(repo))
    for d in (".git", ".clogem", "node_modules", "__pycache__"):
        (repo / d).mkdir()
        (repo / d / "x.py").write_text("x", encoding="utf-8")
    assert compute_repo_fingerprint(str(repo)) == f0


# ---- cache round trip -----------------------------------------------------


def _ctags_out(repo: Path) -> str:
    return json.dumps({"name": "Foo", "path": "a.py", "lineNumber": 1, "kind": "class"}) + "\n"


def _patch_ctags(monkeypatch, repo, calls):
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))

    def fake_run(cmd, **kw):
        if cmd[0] == "git":  # scan-policy file listing; force the walk fallback
            return subprocess.CompletedProcess(cmd, 128, stdout=b"", stderr=b"")
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=_ctags_out(repo), stderr="")

    monkeypatch.setattr(symbols.subprocess, "run", fake_run)


def test_cache_written_and_reused(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    calls = []
    _patch_ctags(monkeypatch, repo, calls)
    idx = SymbolIndex(str(repo))
    assert [t.name for t in idx.ensure_built()] == ["Foo"]
    assert len(calls) == 1
    data = json.loads(Path(idx.cache_path).read_text(encoding="utf-8"))
    assert data["schema"] == 2
    assert data["repo"] == os.path.realpath(str(repo))
    assert data["ctags"] == "Universal Ctags 6.0.0"
    assert data["fingerprint"] == compute_repo_fingerprint(str(repo))
    if os.name != "nt":
        assert (os.stat(idx.cache_path).st_mode & 0o777) == 0o600
    idx2 = SymbolIndex(str(repo))
    assert [t.name for t in idx2.ensure_built()] == ["Foo"]
    assert len(calls) == 1  # served from cache


def test_cache_rebuilt_when_file_changes(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    calls = []
    _patch_ctags(monkeypatch, repo, calls)
    SymbolIndex(str(repo)).ensure_built()
    (repo / "c.py").write_text("y = 2\n", encoding="utf-8")
    SymbolIndex(str(repo)).ensure_built()
    assert len(calls) == 2


@pytest.mark.parametrize("field,value", [("schema", 1), ("ctags", "other"), ("repo", "/elsewhere"), ("fingerprint", "bad")])
def test_cache_rejected_on_mismatch(tmp_path, monkeypatch, field, value):
    repo = _repo(tmp_path)
    calls = []
    _patch_ctags(monkeypatch, repo, calls)
    idx = SymbolIndex(str(repo))
    idx.ensure_built()
    p = Path(idx.cache_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    data[field] = value
    p.write_text(json.dumps(data), encoding="utf-8")
    SymbolIndex(str(repo)).ensure_built()
    assert len(calls) == 2


def test_cache_tags_outside_repo_dropped(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET\n", encoding="utf-8")
    calls = []
    _patch_ctags(monkeypatch, repo, calls)
    idx = SymbolIndex(str(repo))
    idx.ensure_built()
    p = Path(idx.cache_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["tags"].append({"name": "Evil", "path": str(outside), "line": 1, "kind": "class"})
    p.write_text(json.dumps(data), encoding="utf-8")
    idx2 = SymbolIndex(str(repo))
    names = [t.name for t in idx2.ensure_built()]
    assert "Evil" not in names
    assert idx2.resolve_symbol_to_snippet("Evil") is None


def test_fresh_ctags_output_outside_repo_dropped(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET\n", encoding="utf-8")
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))
    out = _ctags_out(repo) + json.dumps(
        {"name": "Evil", "path": str(outside), "lineNumber": 1, "kind": "class"}
    ) + "\n" + json.dumps(
        {"name": "Evil2", "path": "../secret.txt", "lineNumber": 1, "kind": "class"}
    ) + "\n"
    monkeypatch.setattr(
        symbols.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    )
    names = [t.name for t in SymbolIndex(str(repo)).ensure_built()]
    assert names == ["Foo"]


# ---- path safety at open time ---------------------------------------------


def test_resolve_rejects_outside_absolute_path(tmp_path):
    repo = _repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET\n", encoding="utf-8")
    idx = SymbolIndex(str(repo), tag_records=[TagMatch("Evil", str(outside), 1, "class")])
    assert idx.resolve_symbol_to_snippet("Evil") is None
    assert idx.resolve_symbol_to_snippet_preferring_paths("Evil") is None


def test_resolve_rejects_dotdot_path(tmp_path):
    repo = _repo(tmp_path)
    (tmp_path / "secret.txt").write_text("TOPSECRET\n", encoding="utf-8")
    idx = SymbolIndex(
        str(repo), tag_records=[TagMatch("Evil", str(repo / ".." / "secret.txt"), 1, "class")]
    )
    assert idx.resolve_symbol_to_snippet("Evil") is None
    assert idx.resolve_symbol_to_snippet_preferring_paths("Evil") is None


def test_resolve_rejects_symlink_escape(tmp_path):
    repo = _repo(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET\n", encoding="utf-8")
    link = repo / "link.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    idx = SymbolIndex(str(repo), tag_records=[TagMatch("Evil", str(link), 1, "class")])
    assert idx.resolve_symbol_to_snippet("Evil") is None
    assert idx.resolve_symbol_to_snippet_preferring_paths("Evil") is None


def test_resolve_allows_repo_file(tmp_path):
    repo = _repo(tmp_path)
    idx = SymbolIndex(str(repo), tag_records=[TagMatch("Foo", str(repo / "a.py"), 1, "class")])
    assert "class Foo" in idx.resolve_symbol_to_snippet("Foo").snippet
    assert "class Foo" in idx.resolve_symbol_to_snippet_preferring_paths("Foo").snippet


def test_sibling_prefix_dir_not_treated_as_inside(tmp_path):
    repo = _repo(tmp_path)
    sib = tmp_path / "repo2"
    sib.mkdir()
    f = sib / "x.py"
    f.write_text("secret\n", encoding="utf-8")
    idx = SymbolIndex(str(repo), tag_records=[TagMatch("S", str(f), 1, "class")])
    assert idx.resolve_symbol_to_snippet("S") is None


# ---- ctags_status ---------------------------------------------------------


def _patch_which(monkeypatch, found):
    monkeypatch.setattr(symbols.shutil, "which", lambda t: f"/usr/bin/{t}" if t in found else None)


def _patch_run(monkeypatch, version, features):
    def fake(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=version, stderr="")
        if "--list-features" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=features, stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    monkeypatch.setattr(symbols.subprocess, "run", fake)


def test_ctags_status_present(monkeypatch):
    _patch_which(monkeypatch, {"universal-ctags"})
    _patch_run(monkeypatch, "Universal Ctags 6.0.0, Copyright\n", "#NAME DESCRIPTION\njson yes\n")
    st = ctags_status()
    assert st.available and st.json_supported
    assert st.tool == "universal-ctags"
    assert st.version == "Universal Ctags 6.0.0, Copyright"


def test_ctags_status_missing(monkeypatch):
    _patch_which(monkeypatch, set())
    st = ctags_status()
    assert not st.available and st.tool is None and st.hint


def test_ctags_status_exuberant(monkeypatch):
    _patch_which(monkeypatch, {"ctags"})
    _patch_run(monkeypatch, "Exuberant Ctags 5.8, Copyright\n", "")
    st = ctags_status()
    assert not st.available and st.hint


def test_ctags_status_no_json(monkeypatch):
    _patch_which(monkeypatch, {"ctags"})
    _patch_run(monkeypatch, "Universal Ctags 6.0.0\n", "#NAME\nxref yes\n")
    st = ctags_status()
    assert not st.available and not st.json_supported


def test_ensure_built_unavailable_sets_reason(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(False))
    idx = SymbolIndex(str(repo))
    assert idx.ensure_built() == []
    assert idx.unavailable_reason


# ---- indexing failures explain themselves ---------------------------------


def test_ensure_built_nonzero_exit_sets_reason(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))
    stderr = "ctags: bad option\n" + "x" * 500
    monkeypatch.setattr(
        symbols.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, stdout="SECRET", stderr=stderr),
    )
    idx = SymbolIndex(str(repo))
    assert idx.ensure_built() == []
    assert idx.unavailable_reason.startswith("ctags failed while indexing (exit 2): ctags: bad option")
    assert "SECRET" not in idx.unavailable_reason
    assert "xxx" not in idx.unavailable_reason
    note = symbols.symbol_lookup_note(idx)
    assert note.startswith("Symbol lookup unavailable: ctags failed while indexing")


def test_ensure_built_nonzero_exit_long_first_line_truncated(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))
    monkeypatch.setattr(
        symbols.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="y" * 1000),
    )
    idx = SymbolIndex(str(repo))
    idx.ensure_built()
    assert idx.unavailable_reason.count("y") == 200


@pytest.mark.parametrize(
    "exc", [subprocess.TimeoutExpired(cmd="ctags", timeout=5), OSError("boom /secret/path")]
)
def test_ensure_built_exception_sets_reason(tmp_path, monkeypatch, exc):
    repo = _repo(tmp_path)
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))

    def fake_run(cmd, **kw):
        raise exc

    monkeypatch.setattr(symbols.subprocess, "run", fake_run)
    idx = SymbolIndex(str(repo))
    assert idx.ensure_built() == []
    assert idx.unavailable_reason == f"ctags failed while indexing: {type(exc).__name__}"
    assert symbols.symbol_lookup_note(idx).startswith("Symbol lookup unavailable: ctags failed")


def test_ensure_built_success_leaves_reason_empty_and_clears_old(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    _patch_ctags(monkeypatch, repo, [])
    idx = SymbolIndex(str(repo))
    idx.unavailable_reason = "stale failure"
    idx._tag_records = None
    assert [t.name for t in idx.ensure_built()] == ["Foo"]
    assert not idx.unavailable_reason
    assert symbols.symbol_lookup_note(idx) == ""


# ---- shared scan policy ---------------------------------------------------


def _policy_repo(tmp_path: Path) -> Path:
    repo = _repo(tmp_path)
    (repo / ".clogemignore").write_text("ignored/\n", encoding="utf-8")
    (repo / "ignored").mkdir()
    (repo / "ignored" / "i.py").write_text("class Hidden: pass\n", encoding="utf-8")
    (repo / ".env").write_text("A=1\n", encoding="utf-8")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "n.js").write_text("x\n", encoding="utf-8")
    return repo


def test_fingerprint_ignores_ignored_and_sensitive_files(tmp_path):
    repo = _repo(tmp_path)
    (repo / ".clogemignore").write_text("ignored/\n", encoding="utf-8")
    f0 = compute_repo_fingerprint(str(repo))
    (repo / "ignored").mkdir()
    (repo / "ignored" / "i.py").write_text("x = 1\n", encoding="utf-8")
    (repo / ".env").write_text("A=1\n", encoding="utf-8")
    (repo / "id_rsa").write_text("k\n", encoding="utf-8")
    assert compute_repo_fingerprint(str(repo)) == f0
    (repo / ".clogemignore").write_text("ignored/\n# changed\n", encoding="utf-8")
    assert compute_repo_fingerprint(str(repo)) != f0


def test_ctags_gets_only_policy_files_on_stdin(tmp_path, monkeypatch):
    repo = _policy_repo(tmp_path)
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))
    seen = {}

    def fake_run(cmd, **kw):
        if cmd[0] != "universal-ctags":  # git calls from the scan policy
            return subprocess.CompletedProcess(cmd, 128, stdout=b"", stderr=b"")
        seen["cmd"] = cmd
        seen["input"] = kw.get("input")
        return subprocess.CompletedProcess(cmd, 0, stdout=_ctags_out(repo), stderr="")

    monkeypatch.setattr(symbols.subprocess, "run", fake_run)
    assert [t.name for t in SymbolIndex(str(repo)).ensure_built()] == ["Foo"]
    cmd = seen["cmd"]
    assert "-R" not in cmd and "." not in cmd
    assert cmd[cmd.index("-L") + 1] == "-"
    assert "--output-format=json" in cmd
    lines = seen["input"].splitlines()
    assert lines == [".clogemignore", "a.py"]


def test_ctags_not_run_when_no_files(tmp_path, monkeypatch):
    repo = tmp_path / "empty"
    repo.mkdir()
    (repo / ".env").write_text("A=1\n", encoding="utf-8")
    monkeypatch.setattr(symbols, "ctags_status", lambda *a, **k: _fake_status(True))

    def fake_run(cmd, **kw):
        raise AssertionError("ctags must not run")

    monkeypatch.setattr(symbols.subprocess, "run", fake_run)
    assert SymbolIndex(str(repo)).ensure_built() == []
