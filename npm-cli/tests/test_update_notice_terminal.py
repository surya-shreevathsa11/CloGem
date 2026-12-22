"""The update notice on a real terminal: shown once a day, from the cache, never blocking start (#64)."""
from __future__ import annotations

import json
import os
import select
import signal
import sys
import time

import pytest

pty = pytest.importorskip("pty")

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _session(tmp_path, *, cache=None, extra_env=None, timeout=40.0):
    """Start clogem on a terminal, wait for the prompt, send /exit, return everything it printed."""
    data = tmp_path / "data"
    (data / "state").mkdir(parents=True, exist_ok=True)
    if cache is not None:
        (data / "state" / "update-check.json").write_text(json.dumps(cache))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("codex", "gemini"):  # the boot check only needs them to exist
        f = bin_dir / tool
        f.write_text("#!/bin/sh\nexit 0\n")
        f.chmod(0o755)
    env = os.environ.copy()
    for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "ANTHROPIC_API_KEY", "CLOGEM_NO_UPDATE_CHECK", "CLOGEM_GOD_MODE"):
        env.pop(k, None)
    env.update(
        HOME=str(tmp_path / "home"), CLOGEM_HOME=str(data), CLOGEM_CONFIG_DIR=str(tmp_path / "cfg"),
        CLOGEM_CODEX_CMD=str(bin_dir / "codex"), CLOGEM_GEMINI_CMD=str(bin_dir / "gemini"),
        CLOGEM_DOCTOR_OFFLINE="1", PYTHONPATH=PKG, TERM="xterm", CLOGEM_VECTOR_RAG="0",
        CLOGEM_LEGACY_STATE_DIR="", CLOGEM_AUTO_PERMISSIONS="no",
    )
    env.update(extra_env or {})
    (tmp_path / "home").mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    pid, fd = pty.fork()
    if pid == 0:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.chdir(work)
        os.execvpe(sys.executable, [sys.executable, "-m", "clogem.cli", "--skip-setup"], env)
    seen, sent, end = b"", False, time.time() + timeout
    while time.time() < end:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            seen += chunk
        if not sent and (b"Next" in seen or b"\xe2\x80\xba" in seen):  # the prompt is up
            time.sleep(0.4)
            os.write(fd, b"/exit\r")
            sent = True
    done, _status = os.waitpid(pid, os.WNOHANG)
    if done == 0:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    return seen.decode("utf-8", "replace")


def _fresh(latest="9.9.9", notified_at=0):
    return {"latest": latest, "checked_at": time.time(), "notified_at": notified_at}


def test_notice_is_shown_once_from_the_cache_then_not_again_for_a_day(tmp_path):
    first = _session(tmp_path, cache=_fresh())
    assert "clogem 9.9.9 is available" in first and "Run: clogem update" in first
    second = _session(tmp_path)  # same state folder, cache now says it was shown
    assert "Goodbye" in second and "is available" not in second


def test_opt_out_hides_it(tmp_path):
    out = _session(tmp_path, cache=_fresh(), extra_env={"CLOGEM_NO_UPDATE_CHECK": "1"})
    assert "Goodbye" in out and "is available" not in out


def test_nothing_is_shown_when_already_current(tmp_path):
    out = _session(tmp_path, cache=_fresh(latest="0.0.1"))
    assert "Goodbye" in out and "is available" not in out
