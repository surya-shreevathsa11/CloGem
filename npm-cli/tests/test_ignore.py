from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from clogem.context import ignore as ign
from clogem.context.ignore import IgnoreRules, iter_workspace_files

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
needs_symlinks = pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")


def _w(root: Path, rel: str, text: str = "x\n") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _rels(root, **kw):
    return [os.path.relpath(p, root).replace(os.sep, "/") for p in iter_workspace_files(str(root), **kw)]


def _git_init(root: Path) -> None:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)


# ---- IgnoreRules ----------------------------------------------------------


def test_rules_basic_patterns(tmp_path):
    _w(tmp_path, ".clogemignore", "# comment\n\n*.log\nbuild_out/\n/top.txt\ndocs/**/draft.md\n!keep.log\n")
    r = IgnoreRules.load(str(tmp_path))
    assert r.is_ignored("a.log")
    assert r.is_ignored("deep/er/a.log")
    assert not r.is_ignored("keep.txt")
    assert r.is_ignored("build_out", is_dir=True)
    assert not r.is_ignored("build_out", is_dir=False)  # dir-only pattern
    assert r.is_ignored("x/build_out/f.py") is True  # parent dir component matches
    assert r.is_ignored("top.txt")
    assert not r.is_ignored("sub/top.txt")  # anchored
    assert r.is_ignored("docs/draft.md")  # ** = zero segments
    assert r.is_ignored("docs/a/b/draft.md")
    assert not r.is_ignored("other/draft.md")
    # negation is unsupported and ignored: keep.log still matches *.log
    assert r.is_ignored("keep.log")


def test_rules_question_mark_and_case_sensitive(tmp_path):
    _w(tmp_path, ".clogemignore", "f?le.txt\nREADME.md\n")
    r = IgnoreRules.load(str(tmp_path))
    assert r.is_ignored("file.txt")
    assert not r.is_ignored("fiile.txt")
    assert r.is_ignored("README.md")
    assert not r.is_ignored("readme.md")


def test_rules_slash_pattern_is_anchored_to_root(tmp_path):
    _w(tmp_path, ".clogemignore", "src/gen/*.py\n")
    r = IgnoreRules.load(str(tmp_path))
    assert r.is_ignored("src/gen/a.py")
    assert not r.is_ignored("lib/src/gen/a.py")
    assert not r.is_ignored("src/gen/deep/a.py")


def test_rules_missing_files_ignore_nothing(tmp_path):
    r = IgnoreRules.load(str(tmp_path))
    assert not r.is_ignored("anything.py")


def test_rules_gitignore_only_for_non_git(tmp_path):
    _w(tmp_path, ".gitignore", "*.tmp\n")
    assert IgnoreRules.load(str(tmp_path), use_gitignore=True).is_ignored("a.tmp")
    assert not IgnoreRules.load(str(tmp_path), use_gitignore=False).is_ignored("a.tmp")


# ---- non-git walk ---------------------------------------------------------


def test_walk_lists_files_sorted_and_deterministic(tmp_path):
    for rel in ("b.py", "a.py", "sub/z.py", "sub/c.py"):
        _w(tmp_path, rel)
    got = _rels(tmp_path)
    assert got == sorted(got) == ["a.py", "b.py", "sub/c.py", "sub/z.py"]
    assert got == _rels(tmp_path)


def test_walk_yields_absolute_paths(tmp_path):
    _w(tmp_path, "a.py")
    got = list(iter_workspace_files(str(tmp_path)))
    assert got and all(os.path.isabs(p) for p in got)


def test_walk_honours_clogemignore_and_root_gitignore(tmp_path):
    _w(tmp_path, ".gitignore", "*.tmp\ngen/\n")
    _w(tmp_path, ".clogemignore", "secret_notes.md\n/vendor_copy/\n")
    for rel in ("a.py", "x.tmp", "gen/g.py", "secret_notes.md", "vendor_copy/v.py", "sub/vendor_copy/v.py"):
        _w(tmp_path, rel)
    got = _rels(tmp_path)
    assert "a.py" in got
    assert "x.tmp" not in got
    assert "gen/g.py" not in got
    assert "secret_notes.md" not in got
    assert "vendor_copy/v.py" not in got
    assert "sub/vendor_copy/v.py" in got  # anchored pattern only hits the root one


def test_always_excluded_regardless_of_ignore_files(tmp_path):
    _w(tmp_path, ".clogemignore", "# nothing\n!.env\n!node_modules/\n")
    _w(tmp_path, "ok.py")
    for rel in (
        ".env", "id_rsa", "credentials.json", "node_modules/p/i.js", ".git/config",
        ".clogem/state.json", ".ssh/known_hosts", "sub/.env.local", "certs/server.pem",
    ):
        _w(tmp_path, rel)
    assert _rels(tmp_path) == [".clogemignore", "ok.py"]


def test_exclude_dir_names_override(tmp_path):
    _w(tmp_path, "a.py")
    _w(tmp_path, "skipme/b.py")
    assert _rels(tmp_path, exclude_dir_names={"skipme"}) == ["a.py"]


@needs_symlinks
def test_symlinks_never_listed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _w(repo, "real.py")
    outside = _w(tmp_path, "outside.py")
    os.symlink(outside, repo / "escape.py")
    os.symlink(repo / "real.py", repo / "inside_link.py")
    os.symlink(tmp_path, repo / "dirlink")
    assert _rels(repo) == ["real.py"]


def test_extension_filter_size_cap_and_max_files(tmp_path):
    _w(tmp_path, "a.py")
    _w(tmp_path, "b.PY")
    _w(tmp_path, "c.md")
    _w(tmp_path, "big.py", "x" * 100)
    assert _rels(tmp_path, include_exts={".py"}) == ["a.py", "b.PY", "big.py"]
    assert _rels(tmp_path, include_exts=[".py"], max_bytes_per_file=10) == ["a.py", "b.PY"]
    assert _rels(tmp_path, max_files=2) == ["a.py", "b.PY"]


def test_unreadable_entries_do_not_raise(tmp_path, monkeypatch):
    _w(tmp_path, "a.py")
    real = os.path.getsize

    def boom(p):
        raise OSError("nope")

    monkeypatch.setattr(os.path, "getsize", boom)
    assert _rels(tmp_path, max_bytes_per_file=10) == []
    monkeypatch.setattr(os.path, "getsize", real)
    assert _rels(tmp_path) == ["a.py"]


# ---- git work tree --------------------------------------------------------


@needs_git
def test_git_respects_gitignore_root_and_nested(tmp_path):
    _git_init(tmp_path)
    _w(tmp_path, ".gitignore", "*.log\n")
    _w(tmp_path, "pkg/.gitignore", "generated/\n")
    for rel in ("a.py", "x.log", "pkg/b.py", "pkg/generated/g.py", "pkg/y.log", "untracked.py"):
        _w(tmp_path, rel)
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.py", "pkg/b.py"], check=True)
    got = _rels(tmp_path)
    assert "a.py" in got and "pkg/b.py" in got  # tracked
    assert "untracked.py" in got  # untracked but not ignored
    assert "x.log" not in got and "pkg/y.log" not in got
    assert "pkg/generated/g.py" not in got


@needs_git
def test_git_does_not_apply_gitignore_via_clogem_rules_but_clogemignore_applies(tmp_path):
    _git_init(tmp_path)
    _w(tmp_path, ".clogemignore", "docs/\n*.snap\n")
    for rel in ("a.py", "docs/d.md", "t.snap", "src/t.snap"):
        _w(tmp_path, rel)
    got = _rels(tmp_path)
    assert "a.py" in got
    assert "docs/d.md" not in got
    assert "t.snap" not in got and "src/t.snap" not in got


@needs_git
def test_git_always_excludes_sensitive_even_if_tracked(tmp_path):
    _git_init(tmp_path)
    for rel in ("ok.py", ".env", "id_rsa", "credentials.json", "node_modules/p.js", ".clogem/s.json"):
        _w(tmp_path, rel)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-f", "."], check=True)
    assert _rels(tmp_path) == ["ok.py"]


@needs_git
@needs_symlinks
def test_git_symlinks_not_listed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git_init(repo)
    _w(repo, "real.py")
    outside = _w(tmp_path, "outside.py")
    os.symlink(outside, repo / "escape.py")
    assert _rels(repo) == ["real.py"]


@needs_git
def test_git_subdirectory_root_lists_only_subtree(tmp_path):
    _git_init(tmp_path)
    _w(tmp_path, ".gitignore", "*.log\n")
    for rel in ("top.py", "sub/in.py", "sub/in.log", "sub/deep/d.py", "other/o.py"):
        _w(tmp_path, rel)
    sub = tmp_path / "sub"
    assert _rels(sub) == ["deep/d.py", "in.py"]


@needs_git
def test_git_order_deterministic_and_caps(tmp_path):
    _git_init(tmp_path)
    for rel in ("c.py", "a.py", "b.md", "sub/a.py"):
        _w(tmp_path, rel)
    got = _rels(tmp_path)
    assert got == sorted(got)
    assert _rels(tmp_path, include_exts={".py"}) == ["a.py", "c.py", "sub/a.py"]
    assert _rels(tmp_path, max_files=2) == got[:2]


@needs_git
def test_git_unavailable_falls_back_to_walk(tmp_path, monkeypatch):
    _git_init(tmp_path)
    _w(tmp_path, "a.py")
    _w(tmp_path, ".env")

    def boom(*a, **k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(ign.subprocess, "run", boom)
    assert _rels(tmp_path) == ["a.py"]


def test_git_failure_falls_back_to_walk(tmp_path, monkeypatch):
    _w(tmp_path, "a.py")
    _w(tmp_path, ".gitignore", "*.tmp\n")
    _w(tmp_path, "x.tmp")

    def fail(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 128, stdout=b"", stderr=b"fatal")

    monkeypatch.setattr(ign.subprocess, "run", fail)
    assert _rels(tmp_path) == [".gitignore", "a.py"]


@needs_git
def test_git_candidate_cap_bounds_results(tmp_path, monkeypatch):
    _git_init(tmp_path)
    for i in range(10):
        _w(tmp_path, f"f{i}.py")
    monkeypatch.setattr(ign, "_GIT_MAX_CANDIDATES", 3)
    got = _rels(tmp_path)
    assert 0 < len(got) <= 3
    assert len(_rels(tmp_path, max_files=2)) <= 2


@needs_git
def test_git_candidate_cap_stops_reading(tmp_path, monkeypatch):
    _git_init(tmp_path)
    for i in range(10):
        _w(tmp_path, f"f{i}.py")
    monkeypatch.setattr(ign, "_GIT_MAX_CANDIDATES", 4)
    assert len(ign._git_candidates(str(tmp_path))) == 4


@pytest.mark.skipif(os.name == "nt", reason="shell stub")
def test_git_timeout_falls_back_to_walk(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    _w(work, "a.py")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "git"
    stub.write_text("#!/bin/sh\nsleep 30\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(ign, "_GIT_TIMEOUT", 0.5)
    assert ign._git_candidates(str(work)) is None
    assert _rels(work) == ["a.py"]


@needs_git
@needs_symlinks
def test_symlinked_dir_alias_of_sensitive_dir_is_skipped(tmp_path):
    _git_init(tmp_path)
    _w(tmp_path, "ok.py")
    (tmp_path / "docs").symlink_to(tmp_path / ".git")
    assert _rels(tmp_path) == ["ok.py"]
