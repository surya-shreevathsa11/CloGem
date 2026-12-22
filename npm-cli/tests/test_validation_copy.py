from __future__ import annotations

import os
import subprocess
from pathlib import Path

from clogem.safety.validation import copy_git_tracked_repo_to_sandbox, git_tracked_files


def _run(cmd, cwd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True)


def test_git_tracked_copy_excludes_untracked(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    _run(["git", "init"], cwd=str(repo))
    _run(["git", "config", "user.email", "test@example.com"], cwd=str(repo))
    _run(["git", "config", "user.name", "Test"], cwd=str(repo))

    tracked = repo / "tracked.txt"
    tracked.write_text("tracked", encoding="utf-8")
    untracked_dir = repo / "untracked_dir"
    untracked_dir.mkdir()
    (untracked_dir / "x.txt").write_text("untracked", encoding="utf-8")

    _run(["git", "add", "tracked.txt"], cwd=str(repo))
    _run(["git", "commit", "-m", "init"], cwd=str(repo))

    assert "tracked.txt" in git_tracked_files(str(repo))
    assert all("untracked_dir" not in p for p in git_tracked_files(str(repo)))

    sandbox = tmp_path / "sandbox"
    used, copied = copy_git_tracked_repo_to_sandbox(str(repo), str(sandbox))
    assert used is True
    assert copied >= 1
    assert (sandbox / "tracked.txt").exists()
    assert not (sandbox / "untracked_dir" / "x.txt").exists()



def test_sandbox_copy_leaves_secret_files_out(tmp_path):
    from clogem.safety.validation import copy_files_into_folder

    repo = tmp_path / "repo"
    sandbox = tmp_path / "sb"
    (repo / "config").mkdir(parents=True)
    for rel, text in {
        "app.py": "print(1)",
        ".env": "OPENAI_API_KEY=sk-x",
        ".env.example": "OPENAI_API_KEY=",
        "config/.env.local": "T=1",
        "deploy.pem": "-----BEGIN",
    }.items():
        (repo / rel).write_text(text)
    sandbox.mkdir()
    n = copy_files_into_folder(str(repo), str(sandbox), [".env", ".env.example", "app.py", "config/.env.local", "deploy.pem"])
    assert n == 2
    assert sorted(p.name for p in sandbox.iterdir()) == [".env.example", "app.py"]


def test_fallback_copytree_ignore_skips_secrets_and_excluded_dirs(tmp_path):
    import shutil

    from clogem.safety.validation import make_copytree_ignore

    src = tmp_path / "src"
    (src / "node_modules" / "x").mkdir(parents=True)
    (src / "sub").mkdir()
    for rel in ("app.py", ".env", ".env.example", "sub/id_rsa", "sub/ok.txt", "node_modules/x/y.js"):
        (src / rel).write_text("x")
    dst = tmp_path / "dst"
    shutil.copytree(src, dst, ignore=make_copytree_ignore(str(src), {"node_modules"}))
    got = sorted(str(p.relative_to(dst)) for p in dst.rglob("*") if p.is_file())
    assert got == [".env.example", "app.py", "sub/ok.txt"]
