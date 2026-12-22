"""``clogem doctor`` through the real entry point."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from test_workspace_cli import PKG, _bin


def _doctor(tmp_path, *args, env_extra=None, cwd=None):
    bin_dir = _bin(tmp_path)
    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["CLOGEM_CODEX_CMD"] = str(bin_dir / "codex")
    env["CLOGEM_GEMINI_CMD"] = str(bin_dir / "gemini")
    for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY"):
        env.pop(k, None)
    env["CLOGEM_DOCTOR_OFFLINE"] = "1"
    env["PYTHONPATH"] = str(PKG) + os.pathsep + env.get("PYTHONPATH", "")
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, "-m", "clogem.cli", "doctor", *args],
        capture_output=True, text=True, cwd=str(cwd or tmp_path), env=env, timeout=60, stdin=subprocess.DEVNULL,
    )


def test_doctor_prints_a_report_and_fails_when_a_needed_provider_is_missing(tmp_path):
    proc = _doctor(tmp_path, env_extra={"CLOGEM_CODEX_CMD": "/nonexistent/codex", "CLOGEM_GEMINI_CMD": "/nonexistent/gemini", "PATH": "/usr/bin:/bin"})
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "Providers" in proc.stdout and "fix:" in proc.stdout
    assert "\x1b[" not in proc.stdout  # not a terminal


def test_doctor_json_is_machine_readable_and_never_has_keys(tmp_path):
    key = "sk-abcdefghijklmnopqrstuvwxyz123456"
    proc = _doctor(tmp_path, "--json", env_extra={"OPENAI_API_KEY": key})
    data = json.loads(proc.stdout)
    assert set(data) >= {"ok", "checks", "providers"}
    assert key not in proc.stdout and key not in proc.stderr
    assert data["providers"]["codex"]["has_key"] is True


def test_doctor_loads_the_key_file_and_env_wins(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "env").write_text("GEMINI_API_KEY=AIza" + "a" * 35 + "\n")
    os.chmod(cfg / "env", 0o600)
    proc = _doctor(tmp_path, "--json", env_extra={"CLOGEM_CONFIG_DIR": str(cfg), "CLOGEM_GEMINI_CMD": "/nonexistent/gemini"})
    data = json.loads(proc.stdout)
    assert data["providers"]["gemini"]["has_key"] is True and data["providers"]["gemini"]["state"] in ("ready", "unverified")
    assert "AIza" + "a" * 35 not in proc.stdout


def test_doctor_fix_repairs_key_file_permissions(tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    kf = cfg / "env"
    kf.write_text("OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz123456\n")
    os.chmod(kf, 0o666)
    os.chmod(cfg, 0o755)
    proc = _doctor(tmp_path, "--fix", env_extra={"CLOGEM_CONFIG_DIR": str(cfg)})
    # Start-up already repairs loose permissions and says so; doctor --fix covers the same ground.
    assert "tightened" in (proc.stdout + proc.stderr).lower()
    assert oct(kf.stat().st_mode & 0o777) == "0o600"
    assert oct(cfg.stat().st_mode & 0o777) == "0o700"
