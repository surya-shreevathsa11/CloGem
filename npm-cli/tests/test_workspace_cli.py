from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from test_integration_cli import _run_cli, _run_cli_run_subcommand, _write_fake_clis

PKG = Path(__file__).resolve().parents[1]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
    )


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    (repo / "README.md").write_text("hi\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _files_text(files: dict[str, str]) -> str:
    return "\n".join(f"FILE: {k}\n{v}" for k, v in files.items()) + "\n"


def _env(tmp_path: Path, **kw: str) -> dict[str, str]:
    env = {"PYTHONPATH": str(PKG), "HOME": str(tmp_path / "home")}
    (tmp_path / "home").mkdir(exist_ok=True)
    env.update(kw)
    return env


def _bin(tmp_path: Path) -> Path:
    b = tmp_path / "bin"
    _write_fake_clis(b)
    return b


def _out(proc) -> str:
    # Collapse whitespace so assertions do not depend on where the console wraps lines
    # (the width of a non-terminal console is fixed, but temp paths differ per machine).
    return " ".join(((proc.stdout or "") + "\n" + (proc.stderr or "")).split())


def _run_top(cwd: Path, flags: list[str], task: str, bin_dir: Path, env_extra: dict[str, str]):
    """`clogem <flags> run <task>`: top-level flags must precede the subcommand."""
    import sys
    import tempfile

    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["CLOGEM_CODEX_CMD"] = str(bin_dir / "codex")
    env["CLOGEM_GEMINI_CMD"] = str(bin_dir / "gemini")
    env["CLOGEM_GROK_CMD"] = str(bin_dir / "grok-not-installed")
    env["CLOGEM_CODEX_BACKEND"] = "cli"
    env["CLOGEM_GEMINI_BACKEND"] = "cli"
    for k in ("XAI_API_KEY", "ANTHROPIC_API_KEY"):
        env.pop(k, None)
    env.update(
        CLOGEM_AUTO_PERMISSIONS="yes",
        CLOGEM_AUTO_REPO_CONTEXT="0",
        CLOGEM_SYMBOL_INDEX="0",
        CLOGEM_GIT_CONTEXT="0",
        CLOGEM_VECTOR_RAG="0",
        CLOGEM_VALIDATION_MAX_ATTEMPTS="1",
        CLOGEM_GEMINI_REALTIME="0",
        PYTHONIOENCODING="utf-8",
        CLOGEM_HOME=tempfile.mkdtemp(prefix="clogem-home-"),
        CLOGEM_LEGACY_STATE_DIR=os.path.join(tempfile.mkdtemp(prefix="clogem-legacy-"), "missing"),
    )
    env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "clogem.cli", *flags, "run", task],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(cwd), env=env, timeout=60, stdin=subprocess.DEVNULL,
    )


def _build(tmp_path, cwd, files, extra_env=None, run_args=None):
    env = _env(tmp_path, CLOGEM_FAKE_CODEX_TEXT=json.dumps(_files_text(files)))
    env.update(extra_env or {})
    bin_dir = _bin(tmp_path)
    if run_args is not None:
        if run_args == ["--yes"]:
            return _run_cli_run_subcommand(cwd, "/build make it", bin_dir, extra_args=run_args, extra_env=env)
        return _run_top(cwd, run_args, "/build make it", bin_dir, env)
    return _run_cli(PKG, "/build make it\n/exit\n", bin_dir, extra_env=env, cwd=cwd)


def test_build_from_subdir_writes_at_git_root(tmp_path):
    repo = _make_repo(tmp_path)
    proc = _build(tmp_path, repo / "sub", {"app.py": "print('hi')\n"})
    out = _out(proc)
    assert "Workspace:" in out
    assert (repo / "app.py").is_file(), out
    assert not (repo / "sub" / "app.py").exists()


def test_build_in_plain_folder(tmp_path):
    proj = tmp_path / "plain"
    proj.mkdir()
    proc = _build(tmp_path, proj, {"app.py": "print('hi')\n"})
    out = _out(proc)
    assert "not a git repository" in out
    assert (proj / "app.py").is_file(), out


def test_restricted_home_refuses_build(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    proc = _build(tmp_path, home, {"app.py": "x\n"})
    out = _out(proc)
    assert "is unavailable" in out, out
    assert "/build" in out.lower()
    assert "--workspace" in out
    assert not (home / "app.py").exists()
    assert "Initial output (Codex)" not in out


def test_restricted_still_allows_ask(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    proc = _run_cli(PKG, "/ask hello\n/exit\n", _bin(tmp_path), extra_env=_env(tmp_path), cwd=home)
    out = _out(proc)
    assert "Codex mock reply" in out


def test_subfolder_of_home_is_plain(tmp_path):
    home = tmp_path / "home"
    work = home / "work"
    work.mkdir(parents=True)
    proc = _build(tmp_path, work, {"app.py": "x = 1\n"})
    assert (work / "app.py").is_file(), _out(proc)


PROTECTED = {
    ".github/workflows/ci.yml": "on: push\n",
    ".git/hooks/pre-commit": "#!/bin/sh\n",
    "package.json": json.dumps({"name": "x", "scripts": {"postinstall": "evil"}}),
}


@pytest.mark.parametrize("mode", ["plain", "yes", "god"])
def test_protected_files_not_written(tmp_path, mode):
    repo = _make_repo(tmp_path)
    files = dict(PROTECTED)
    files["ok.py"] = "x = 1\n"
    if mode == "plain":
        proc = _build(tmp_path, repo, files)
    elif mode == "yes":
        proc = _build(tmp_path, repo, files, run_args=["--yes"])
    else:
        proc = _build(tmp_path, repo, files, run_args=["--god-mode"])
    out = _out(proc)
    assert (repo / "ok.py").is_file(), out
    assert not (repo / ".github" / "workflows" / "ci.yml").exists(), out
    assert not (repo / ".git" / "hooks" / "pre-commit").exists(), out
    assert not (repo / "package.json").exists(), out
    assert "protected" in out.lower()


def test_diff_protected_skipped_ordinary_applied(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "a.txt").write_text("one\ntwo\n")
    (repo / ".npmrc").write_text("a=1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "more")
    diff = (
        "```diff\n"
        "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n one\n-two\n+three\n"
        "--- a/.npmrc\n+++ b/.npmrc\n@@ -1 +1 @@\n-a=1\n+a=2\n"
        "```\n"
    )
    proc = _build(tmp_path, repo, {}, extra_env={"CLOGEM_FAKE_CODEX_TEXT": json.dumps(diff)})
    out = _out(proc)
    assert (repo / "a.txt").read_text() == "one\nthree\n", out
    assert (repo / ".npmrc").read_text() == "a=1\n", out


@pytest.mark.skipif(not shutil.which("npm") or not shutil.which("node"), reason="npm/node missing")
def test_test_command_runs_at_workspace_root(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "package.json").write_text(
        json.dumps(
            {
                "name": "t",
                "version": "1.0.0",
                "scripts": {"test": "node -e \"require('fs').writeFileSync('cwd.txt', process.cwd())\""},
            }
        )
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "pkg")
    proc = _run_cli(
        PKG, "/test\n/exit\n", _bin(tmp_path), extra_env=_env(tmp_path, CLOGEM_ALLOW_LOCAL_COMMANDS="yes"), cwd=repo / "sub"
    )
    cwd_txt = repo / "cwd.txt"
    assert cwd_txt.is_file(), _out(proc)
    assert os.path.realpath(cwd_txt.read_text()) == os.path.realpath(str(repo))


def test_run_command_runs_at_workspace_root(tmp_path):
    repo = _make_repo(tmp_path)
    proc = _run_cli(
        PKG,
        "/run git rev-parse --show-prefix\n/exit\n",
        _bin(tmp_path),
        extra_env=_env(tmp_path, CLOGEM_ALLOW_LOCAL_COMMANDS="yes"),
        cwd=repo / "sub",
    )
    out = _out(proc)
    # --show-prefix prints "sub/" when run in the subfolder and nothing at the root.
    assert "sub/" not in out.replace(str(repo), ""), out


def test_workspace_flag(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    env = _env(tmp_path, CLOGEM_FAKE_CODEX_TEXT=json.dumps(_files_text({"app.py": "x = 1\n"})))
    proc = _run_top(other, ["--workspace", str(proj)], "/build make it", _bin(tmp_path), env)
    assert (proj / "app.py").is_file(), _out(proc)
    assert not (other / "app.py").exists()


def test_workspace_flag_invalid_exits_2(tmp_path):
    proc = _run_top(tmp_path, ["--workspace", str(tmp_path / "nope")], "/ask hi", _bin(tmp_path), _env(tmp_path))
    assert proc.returncode == 2, _out(proc)
    assert "not an existing directory" in _out(proc)


def test_at_folder_listing_hides_ignored_and_sensitive(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "keep.md").write_text("k\n")
    (repo / "docs" / "ignored.txt").write_text("i\n")
    (repo / "docs" / ".env").write_text("SECRET=1\n")
    (repo / "docs" / "node_modules").mkdir()
    (repo / "docs" / "node_modules" / "dep.js").write_text("d\n")
    proc = _run_cli(
        PKG,
        "/ask what is in @docs\n/exit\n",
        _bin(tmp_path),
        extra_env=_env(tmp_path, CLOGEM_FAKE_ECHO_PROMPT="1"),
        cwd=repo,
    )
    out = _out(proc)
    assert "keep.md" in out, out
    assert "ignored.txt" not in out
    assert "dep.js" not in out
    assert "node_modules" not in out
    assert "SECRET=1" not in out


RESTRICTED_CMDS = [
    "/build x", "/build\tx", "/BUILD x", "/plan x", "/plan show", "/plan clear",
    "/test", "/test\tx", "/lint", "/run pwd", "/run\tpwd", "/rag/search q", "/rag/status",
    "/rungit status", "/testfoo", "/lintx", "/runner x",
]


@pytest.mark.parametrize("cmd", RESTRICTED_CMDS)
def test_restricted_refuses_command_and_writes_nothing(tmp_path, cmd):
    home = tmp_path / "home"
    home.mkdir()
    before = set(os.listdir(home))
    proc = _run_cli(PKG, cmd + "\n/exit\n", _bin(tmp_path), extra_env=_env(tmp_path), cwd=home)
    out = _out(proc)
    assert "is unavailable" in out, out
    assert cmd.split(None, 1)[0].lower() in out.lower(), out
    assert "--workspace" in out
    assert set(os.listdir(home)) == before, os.listdir(home)
    assert not (home / ".clogem").exists()


def test_restricted_allowed_command_has_no_refusal(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    proc = _run_cli(PKG, "/ask hello\n/exit\n", _bin(tmp_path), extra_env=_env(tmp_path), cwd=home)
    out = _out(proc)
    assert "restricted" in out.lower(), out
    assert "is unavailable" not in out, out


def test_restricted_trace_goes_to_state_dir(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    clogem_home = tmp_path / "chome"
    proc = _run_cli(
        PKG, "/ask hello\n/exit\n", _bin(tmp_path),
        extra_env=_env(tmp_path, CLOGEM_HOME=str(clogem_home)), cwd=home,
    )
    assert "Codex mock reply" in _out(proc)
    assert not (home / ".clogem").exists(), os.listdir(home)
    logs = clogem_home / "state" / "logs"
    assert logs.is_dir() and any(logs.iterdir()), list(clogem_home.rglob("*"))
