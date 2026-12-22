import subprocess
from pathlib import Path

from clogem.safety.workspace import is_plausible_project_root


def _git_init(p: Path):
    subprocess.run(["git", "init", "-q", str(p)], check=True)


def test_filesystem_root_rejected(tmp_path):
    assert is_plausible_project_root(Path("/").resolve(), home=tmp_path) is False


def test_home_rejected_even_if_git(tmp_path):
    _git_init(tmp_path)
    assert is_plausible_project_root(tmp_path, home=tmp_path) is False


def test_non_git_dir_rejected(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    assert is_plausible_project_root(proj, home=tmp_path / "other") is False


def test_git_repo_accepted(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _git_init(proj)
    assert is_plausible_project_root(str(proj), home=tmp_path / "other") is True


def test_missing_dir_rejected(tmp_path):
    assert is_plausible_project_root(tmp_path / "nope", home=tmp_path / "h") is False


# --- resolve_workspace -------------------------------------------------------
import os

import pytest

import clogem.safety.workspace as ws_mod
from clogem.safety.workspace import resolve_workspace


def _real(p) -> str:
    return os.path.realpath(str(p))


def test_git_root_from_subdirectory(tmp_path):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    _git_init(repo)
    w = resolve_workspace(repo / "sub", home=tmp_path / "h")
    assert w.kind == "git"
    assert _real(w.root) == _real(repo)
    assert _real(w.launch_dir) == _real(repo / "sub")
    assert "Workspace:" in w.describe()


def test_plain_folder(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    w = resolve_workspace(proj, home=tmp_path / "h")
    assert w.kind == "plain"
    assert _real(w.root) == _real(proj)
    assert "not a git repository" in w.describe()


def test_home_is_restricted_even_if_git(tmp_path):
    _git_init(tmp_path)
    w = resolve_workspace(tmp_path, home=tmp_path)
    assert w.kind == "restricted"
    assert "restricted" in w.describe().lower()
    assert "--workspace" in w.describe()


def test_subfolder_of_home_without_git_is_plain(tmp_path):
    sub = tmp_path / "work"
    sub.mkdir()
    assert resolve_workspace(sub, home=tmp_path).kind == "plain"


def test_symlinked_home_is_restricted(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert resolve_workspace(real, home=link).kind == "restricted"


def test_filesystem_root_restricted(tmp_path):
    assert resolve_workspace("/", home=tmp_path).kind == "restricted"


def test_system_dirs_restricted_injected(tmp_path, monkeypatch):
    etc = tmp_path / "fake" / "etc"
    etc.mkdir(parents=True)
    monkeypatch.setattr(ws_mod, "_SYSTEM_DIRS", frozenset({_real(etc)}))
    assert resolve_workspace(etc, home=tmp_path / "h").kind == "restricted"
    sub = etc / "sub"
    sub.mkdir()
    assert resolve_workspace(sub, home=tmp_path / "h").kind == "plain"


def test_system_prefix_restricted_injected(tmp_path, monkeypatch):
    pre = tmp_path / "fakeproc"
    (pre / "self").mkdir(parents=True)
    monkeypatch.setattr(ws_mod, "_SYSTEM_PREFIXES", (_real(pre),))
    assert resolve_workspace(pre, home=tmp_path / "h").kind == "restricted"
    assert resolve_workspace(pre / "self", home=tmp_path / "h").kind == "restricted"


@pytest.mark.parametrize("d", ["/etc", "/usr", "/proc", "/sys", "/dev"])
def test_real_system_dirs_restricted_when_present(tmp_path, d):
    if not os.path.isdir(d):
        pytest.skip("missing on this host")
    assert resolve_workspace(d, home=tmp_path).kind == "restricted"


def test_subfolder_of_tmp_ok(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    assert resolve_workspace(p, home=tmp_path / "h").kind == "plain"


def test_entry_count_threshold(tmp_path, monkeypatch):
    proj = tmp_path / "big"
    proj.mkdir()
    for i in range(5):
        (proj / f"f{i}").write_text("x")
    monkeypatch.setattr(ws_mod, "MAX_ROOT_ENTRIES", 3)
    w = resolve_workspace(proj, home=tmp_path / "h")
    assert w.kind == "restricted"
    assert "entries" in w.reason


def test_explicit_path(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    w = resolve_workspace(other, explicit=str(proj), home=tmp_path / "h")
    assert _real(w.root) == _real(proj)
    assert _real(w.launch_dir) == _real(other)


def test_explicit_invalid(tmp_path):
    with pytest.raises(ValueError, match="not an existing directory"):
        resolve_workspace(tmp_path, explicit=str(tmp_path / "nope"), home=tmp_path / "h")


def test_explicit_restricted(tmp_path):
    assert resolve_workspace(tmp_path, explicit="/", home=tmp_path / "h").kind == "restricted"


def test_explicit_expanduser(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    w = resolve_workspace(tmp_path, explicit="~/proj", home=tmp_path, environ={"HOME": str(tmp_path)})
    assert _real(w.root) == _real(proj)


def test_env_var(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    w = resolve_workspace(tmp_path, home=tmp_path / "h", environ={"CLOGEM_WORKSPACE": str(proj)})
    assert _real(w.root) == _real(proj)


def test_explicit_beats_env(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    w = resolve_workspace(tmp_path, explicit=str(a), home=tmp_path / "h", environ={"CLOGEM_WORKSPACE": str(b)})
    assert _real(w.root) == _real(a)
