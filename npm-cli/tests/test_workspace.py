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
