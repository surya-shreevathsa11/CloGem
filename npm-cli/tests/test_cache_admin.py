from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clogem.state import cache_admin
from clogem.state.cache_admin import StoreInfo, cache_clear, cache_status
from clogem.core.paths import repo_state_dir, state_dir


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("CLOGEM_HOME", str(home))
    repo = tmp_path / "repo"
    repo.mkdir()
    hub = tmp_path / "hub"
    hub.mkdir()
    monkeypatch.setattr(cache_admin, "_hf_hub_cache", lambda: hub)
    return {"repo": repo, "hub": hub, "home": home}


def _populate(env) -> dict:
    repo = env["repo"]
    rs = repo_state_dir(repo)
    (rs / "vector_db").mkdir(parents=True)
    (rs / "vector_db" / "chunk.bin").write_bytes(b"x" * 100)
    (rs / "ctags_index.json").write_text("{}", encoding="utf-8")
    logs = repo / ".clogem" / "logs"
    logs.mkdir(parents=True)
    (logs / "last-turn.json").write_text("{}", encoding="utf-8")
    (repo / ".clogem" / ".gitignore").write_text("*\n", encoding="utf-8")
    sd = state_dir()
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "session-history.jsonl").write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
    (sd / "memory.json").write_text("{}", encoding="utf-8")
    model = env["hub"] / "models--sentence-transformers--all-MiniLM-L6-v2"
    model.mkdir()
    (model / "w.bin").write_bytes(b"m" * 50)
    other = env["hub"] / "models--other--thing"
    other.mkdir()
    (other / "w.bin").write_bytes(b"o")
    return {"rs": rs, "logs": logs, "sd": sd, "model": model, "other": other}


def _clear(targets, env, *, yes=True, answers=None, interactive=True, all_repos=False):
    out: list[str] = []
    it = iter(answers or [])
    rc = cache_clear(
        targets,
        env["repo"],
        assume_yes=yes,
        input_fn=lambda prompt="": next(it),
        say=out.append,
        all_repos=all_repos,
        interactive=interactive,
    )
    return rc, "\n".join(out)


def test_status_lists_all_stores(env):
    _populate(env)
    infos = cache_status(env["repo"])
    assert [i.name for i in infos] == ["vector", "symbols", "logs", "history", "memory", "model"]
    by = {i.name: i for i in infos}
    assert all(isinstance(i, StoreInfo) and i.exists for i in infos)
    assert by["vector"].size_bytes == 100
    assert by["history"].detail == "2 records"
    assert by["vector"].detail.startswith("updated ")


def test_status_missing_stores(env):
    infos = cache_status(env["repo"])
    assert all(not i.exists and i.size_bytes == 0 for i in infos)


def test_all_clears_only_regenerable(env):
    p = _populate(env)
    rc, _ = _clear(["all"], env)
    assert rc == 0
    assert not (p["rs"] / "vector_db").exists()
    assert not (p["rs"] / "ctags_index.json").exists()
    assert list(p["logs"].iterdir()) == []
    assert (env["repo"] / ".clogem" / ".gitignore").is_file()
    assert (p["sd"] / "session-history.jsonl").is_file()
    assert (p["sd"] / "memory.json").is_file()
    assert p["model"].is_dir()


def test_history_memory_need_name_and_warn(env):
    p = _populate(env)
    rc, out = _clear(["history"], env, yes=False, answers=["n"])
    assert rc == 0 and (p["sd"] / "session-history.jsonl").exists()
    rc, out = _clear(["history", "memory"], env, yes=False, answers=["y"])
    assert rc == 0
    assert "cannot be recovered" in out.lower() or "cannot be undone" in out.lower()
    assert not (p["sd"] / "session-history.jsonl").exists()
    assert not (p["sd"] / "memory.json").exists()


def test_model_only_when_named_and_only_that_folder(env):
    p = _populate(env)
    _clear(["all"], env)
    assert p["model"].exists()
    rc, _ = _clear(["model"], env)
    assert rc == 0
    assert not p["model"].exists()
    assert p["other"].exists()


def test_non_interactive_without_yes_refuses(env):
    p = _populate(env)
    rc, out = _clear(["vector"], env, yes=False, interactive=False)
    assert rc == 2
    assert "--yes" in out
    assert (p["rs"] / "vector_db").exists()


def test_unknown_target_exit_2(env):
    rc, out = _clear(["bogus"], env)
    assert rc == 2
    for name in ("vector", "symbols", "logs", "history", "memory", "model", "all"):
        assert name in out


def test_missing_store_nothing_to_clear(env):
    rc, out = _clear(["vector"], env)
    assert rc == 0
    assert "nothing to clear" in out.lower()


def test_prompt_decline_keeps_data(env):
    p = _populate(env)
    rc, _ = _clear(["vector"], env, yes=False, answers=["no"])
    assert rc == 0
    assert (p["rs"] / "vector_db").exists()


def test_all_repos(env):
    p = _populate(env)
    other = state_dir() / "repos" / "deadbeefdeadbeef"
    (other / "vector_db").mkdir(parents=True)
    (other / "ctags_index.json").write_text("{}", encoding="utf-8")
    _clear(["vector"], env)
    assert other.joinpath("vector_db").exists()
    _clear(["vector", "symbols"], env, all_repos=True)
    assert not other.joinpath("vector_db").exists()
    assert not other.joinpath("ctags_index.json").exists()


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlinked_store_pointing_outside_is_refused(env, tmp_path):
    p = _populate(env)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    import shutil

    shutil.rmtree(p["rs"] / "vector_db")
    os.symlink(victim, p["rs"] / "vector_db")
    rc, out = _clear(["vector"], env)
    assert rc == 1
    assert (victim / "keep.txt").read_text() == "keep"
    assert "refus" in out.lower()


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlink_inside_store_is_unlinked_not_followed(env, tmp_path):
    p = _populate(env)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    os.symlink(victim, p["rs"] / "vector_db" / "link")
    rc, _ = _clear(["vector"], env)
    assert rc == 0
    assert (victim / "keep.txt").read_text() == "keep"
    assert not (p["rs"] / "vector_db").exists()


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_symlinked_logs_dir_outside_is_refused(env, tmp_path):
    p = _populate(env)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    import shutil

    shutil.rmtree(p["logs"])
    os.symlink(victim, p["logs"])
    rc, _ = _clear(["logs"], env)
    assert rc == 1
    assert (victim / "keep.txt").exists()


def _symlink_clogem(env, tmp_path):
    x = tmp_path / "X"
    (x / "logs").mkdir(parents=True)
    (x / "logs" / "keep.txt").write_text("keep", encoding="utf-8")
    os.symlink(x, env["repo"] / ".clogem")
    return x


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
@pytest.mark.parametrize("target", ["logs", "all"])
def test_symlinked_clogem_dir_is_refused(env, tmp_path, target):
    x = _symlink_clogem(env, tmp_path)
    rc, out = _clear([target], env)
    assert rc == 1
    assert "symlink" in out
    assert (x / "logs" / "keep.txt").exists()


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_status_with_symlinked_clogem_does_not_raise(env, tmp_path):
    _symlink_clogem(env, tmp_path)
    infos = {i.name: i for i in cache_status(env["repo"])}
    assert infos["logs"].exists
    assert "symlink" in infos["logs"].detail


def test_normal_logs_clear_keeps_gitignore(env):
    p = _populate(env)
    rc, _ = _clear(["logs"], env)
    assert rc == 0
    assert list(p["logs"].iterdir()) == []
    assert (env["repo"] / ".clogem" / ".gitignore").exists()


def test_failure_reported_and_continues(env, monkeypatch):
    p = _populate(env)
    real = cache_admin._delete_path

    def boom(path):
        if path.name == "vector_db":
            raise PermissionError("denied")
        return real(path)

    monkeypatch.setattr(cache_admin, "_delete_path", boom)
    rc, out = _clear(["vector", "symbols"], env)
    assert rc == 1
    assert "denied" in out
    assert not (p["rs"] / "ctags_index.json").exists()


def test_is_within_managed_root(tmp_path):
    root = tmp_path / "a"
    root.mkdir()
    assert cache_admin._is_within(root / "x", [root])
    assert not cache_admin._is_within(tmp_path / "b", [root])
    assert not cache_admin._is_within(tmp_path / "a-evil", [root])


def _cli(args, env_extra, cwd, stdin=""):
    env = os.environ.copy()
    env.update(env_extra)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    return subprocess.run(
        [sys.executable, "-m", "clogem.cli", *args],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
        timeout=60,
    )


def test_cli_cache_status_and_clear(env, tmp_path):
    p = _populate(env)
    e = {"CLOGEM_HOME": str(env["home"]), "HF_HUB_CACHE": str(env["hub"])}
    r = _cli(["cache", "status"], e, env["repo"])
    assert r.returncode == 0, r.stderr
    for name in ("vector", "symbols", "logs", "history", "memory", "model"):
        assert name in r.stdout
    r = _cli(["cache", "clear", "vector"], e, env["repo"], stdin="")
    assert r.returncode == 2
    assert (p["rs"] / "vector_db").exists()
    r = _cli(["cache", "clear", "--yes", "bogus"], e, env["repo"])
    assert r.returncode == 2
