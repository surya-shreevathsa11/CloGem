from __future__ import annotations

import os
from pathlib import Path

from clogem.context.repo_awareness import (
    AutoRepoContextConfig,
    build_repo_context_block,
    expand_dependency_closure,
    extract_task_keywords,
)


def test_extract_task_keywords_basic():
    kws = extract_task_keywords("Build a dashboard UI using Tailwind and charts")
    assert "dashboard" in kws or "charts" in kws


def test_python_dependency_closure_imports(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    # b.py imports nothing; a.py imports b.py.
    (repo / "b.py").write_text(
        "def meaning_of_life():\n    return 42\n",
        encoding="utf-8",
    )
    (repo / "a.py").write_text(
        "from b import meaning_of_life\n\n\ndef run():\n    return meaning_of_life()\n",
        encoding="utf-8",
    )

    a = str(repo / "a.py")
    closure = expand_dependency_closure([a], str(repo), max_files=5, max_depth=2)
    assert any(p.endswith("b.py") for p in closure)


def test_build_repo_context_block_includes_snippets(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "b.py").write_text(
        "def meaning_of_life():\n    return 42\n",
        encoding="utf-8",
    )
    (repo / "a.py").write_text(
        "from b import meaning_of_life\n\n\ndef run():\n    return meaning_of_life()\n",
        encoding="utf-8",
    )

    cfg = AutoRepoContextConfig(enabled=True, max_chars=6000, max_files=6, max_depth=2)
    block = build_repo_context_block(
        str(repo),
        task="How does meaning_of_life work? Please implement fix for run()",
        max_chars=cfg.max_chars,
        max_files=cfg.max_files,
        max_depth=cfg.max_depth,
    )
    assert "b.py" in block or "a.py" in block



def test_iter_source_files_skips_clogem_and_sensitive(tmp_path: Path):
    from clogem.context.repo_awareness import iter_source_files

    (tmp_path / ".clogem").mkdir()
    (tmp_path / ".clogem" / "manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".idea").mkdir()
    (tmp_path / ".idea" / "w.json").write_text("{}", encoding="utf-8")
    (tmp_path / "credentials.json").write_text("{}", encoding="utf-8")
    (tmp_path / "secrets_helper.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    got = {Path(p).name for p in iter_source_files(str(tmp_path))}
    assert got == {"app.py", "secrets_helper.py"}


import sys

import pytest


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_iter_source_files_skips_symlink_escapes(tmp_path: Path):
    from clogem.context.repo_awareness import iter_source_files

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("TOKEN = 'x'\n")
    (outside / "dirfile.py").write_text("y = 1\n")
    (repo / "src" / "ok.py").write_text("x = 1\n")
    (repo / "src" / "creds.py").symlink_to(outside / "secret.py")
    (repo / "linked").symlink_to(outside, target_is_directory=True)
    got = {os.path.relpath(p, repo) for p in iter_source_files(str(repo))}
    assert got == {os.path.join("src", "ok.py")}


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_dependency_expansion_does_not_follow_escaping_symlink(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.py").write_text("X = 1\n")
    (repo / "evil.py").symlink_to(outside / "evil.py")
    (repo / "a.py").write_text("import evil\n")
    closure = expand_dependency_closure([str(repo / "a.py")], str(repo))
    assert [os.path.basename(p) for p in closure] == ["a.py"]


def test_iter_source_files_honours_clogemignore_and_gitignore(tmp_path: Path):
    from clogem.context.repo_awareness import iter_source_files

    (tmp_path / ".clogemignore").write_text("gen/\n*.snap.json\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("local_only.py\n", encoding="utf-8")
    (tmp_path / "gen").mkdir()
    (tmp_path / "gen" / "g.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "a.snap.json").write_text("{}", encoding="utf-8")
    (tmp_path / "local_only.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "keep.py").write_text("x = 1\n", encoding="utf-8")
    got = {os.path.relpath(p, tmp_path) for p in iter_source_files(str(tmp_path))}
    assert got == {"keep.py"}


def test_repo_context_never_includes_ignored_or_sensitive(tmp_path: Path):
    from clogem.context.repo_awareness import iter_source_files

    (tmp_path / ".clogemignore").write_text("private/\n", encoding="utf-8")
    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "p.py").write_text("PRIVATE_MARK = 1\n", encoding="utf-8")
    (tmp_path / ".env").write_text("API=1\n", encoding="utf-8")
    (tmp_path / "ok.py").write_text("ok = 1\n", encoding="utf-8")
    names = {Path(p).name for p in iter_source_files(str(tmp_path))}
    assert names == {"ok.py"}
