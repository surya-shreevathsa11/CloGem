from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from clogem.core import paths
from clogem.services.plan_pipeline import write_plan_file
from clogem.state.turn_trace import begin_turn, end_turn, stage, write_last_turn


def test_data_root_linux(tmp_path: Path):
    assert paths.data_root(tmp_path, {}, "linux") == tmp_path / ".local" / "share" / "clogem"


def test_data_root_macos(tmp_path: Path):
    assert (
        paths.data_root(tmp_path, {}, "darwin")
        == tmp_path / "Library" / "Application Support" / "clogem"
    )


def test_data_root_windows(tmp_path: Path):
    assert paths.data_root(tmp_path, {}, "win32") == tmp_path / "AppData" / "Local" / "clogem"
    local = tmp_path / "local"
    assert paths.data_root(tmp_path, {"LOCALAPPDATA": str(local)}, "win32") == local / "clogem"
    roaming = tmp_path / "roaming"
    assert paths.data_root(tmp_path, {"APPDATA": str(roaming)}, "win32") == roaming / "clogem"


def test_data_root_clogem_home_wins(tmp_path: Path):
    custom = tmp_path / "custom"
    env = {"CLOGEM_HOME": str(custom)}
    for plat in ("linux", "darwin", "win32"):
        assert paths.data_root(tmp_path, env, plat) == custom


def test_data_root_empty_clogem_home_ignored(tmp_path: Path):
    assert paths.data_root(tmp_path, {"CLOGEM_HOME": "  "}, "linux") == (
        tmp_path / ".local" / "share" / "clogem"
    )


def test_state_dir(tmp_path: Path):
    env = {"CLOGEM_HOME": str(tmp_path)}
    assert paths.state_dir(tmp_path, env, "linux") == tmp_path / "state"


def test_repo_state_dir_stable_and_distinct(tmp_path: Path):
    env = {"CLOGEM_HOME": str(tmp_path / "h")}
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    da = paths.repo_state_dir(str(a), tmp_path, env, "linux")
    assert da == paths.repo_state_dir(str(a), tmp_path, env, "linux")
    assert da != paths.repo_state_dir(str(b), tmp_path, env, "linux")
    assert da.parent == tmp_path / "h" / "state" / "repos"
    assert len(da.name) == 16


def test_ensure_private_dir_mode(tmp_path: Path):
    target = tmp_path / "x" / "y"
    paths.ensure_private_dir(target)
    assert target.is_dir()
    if os.name != "nt":
        assert stat.S_IMODE(target.stat().st_mode) == 0o700


def test_ensure_project_clogem_dir_writes_gitignore_once(tmp_path: Path):
    d = tmp_path / ".clogem"
    paths.ensure_project_clogem_dir(d)
    gi = d / ".gitignore"
    assert gi.read_text(encoding="utf-8") == "*\n"
    gi.write_text("custom\n", encoding="utf-8")
    paths.ensure_project_clogem_dir(d)
    assert gi.read_text(encoding="utf-8") == "custom\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_fresh_git_repo_shows_no_clogem_entries(tmp_path: Path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    write_plan_file(str(tmp_path), "# plan")
    tr = begin_turn()
    with stage("build"):
        pass
    end_turn()
    write_last_turn(tr, str(tmp_path / ".clogem" / "logs"))
    out = subprocess.run(
        ["git", "status", "--porcelain", "-uall"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert ".clogem" not in out


def test_write_plan_file_adds_gitignore(tmp_path: Path):
    write_plan_file(str(tmp_path), "# plan")
    assert (tmp_path / ".clogem" / ".gitignore").read_text(encoding="utf-8") == "*\n"
