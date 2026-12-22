"""Setup and key through a real pseudo-terminal: Ctrl-C and hidden input (#55, #61)."""
from __future__ import annotations

import os
import select
import signal
import stat
import sys
import time

import pytest

pty = pytest.importorskip("pty")

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(tmp_path, args, script, timeout=30.0):
    """Run ``clogem <args>`` on a terminal, answering each prompt in ``script`` once it appears."""
    env = os.environ.copy()
    for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY",
              "CLOGEM_AUTO_PERMISSIONS", "CLOGEM_GOD_MODE"):
        env.pop(k, None)
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    for tool in ("git", "curl", "node", "npm"):
        f = fake / tool
        f.write_text("#!/bin/sh\nexit 0\n")
        f.chmod(0o755)
    env.update(
        HOME=str(tmp_path / "home"), CLOGEM_HOME=str(tmp_path / "data"), CLOGEM_CONFIG_DIR=str(tmp_path / "cfg"),
        CLOGEM_DOCTOR_OFFLINE="1", PYTHONPATH=PKG, TERM="xterm", PATH=f"{fake}:/usr/bin:/bin",
    )
    (tmp_path / "home").mkdir(exist_ok=True)
    pid, fd = pty.fork()
    if pid == 0:
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # a real terminal session does not ignore Ctrl-C
        os.execvpe(sys.executable, [sys.executable, "-m", "clogem.cli", *args], env)
    seen, sent, end = b"", 0, time.time() + timeout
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
        if sent < len(script) and script[sent][0].encode() in seen:
            time.sleep(0.15)
            os.write(fd, script[sent][1].encode())
            seen += b"\n<<SENT>>\n"
            sent += 1
    done, status = os.waitpid(pid, os.WNOHANG)
    timed_out = done == 0
    if timed_out:
        os.kill(pid, signal.SIGKILL)
        _, status = os.waitpid(pid, 0)
    return seen.decode("utf-8", "replace"), os.waitstatus_to_exitcode(status), timed_out


def test_one_ctrl_c_at_a_prompt_ends_setup_politely(tmp_path):
    out, code, timed_out = _run(tmp_path, ["setup"], [("choose 1, 2 or 3", "\x03")])
    assert not timed_out, out[-400:]
    assert code == 130
    assert "Setup cancelled. Run clogem setup when you are ready." in out
    assert "Traceback" not in out
    assert not (tmp_path / "data" / "setup-done").exists()


def test_one_ctrl_c_while_typing_a_key_cancels_without_saving(tmp_path):
    out, code, timed_out = _run(tmp_path, ["key", "gemini"], [("typing is hidden", "AIzaPARTIAL\x03")])
    assert not timed_out, out[-400:]
    assert code == 130 and "Traceback" not in out
    assert not (tmp_path / "cfg" / "env").exists()


def test_a_typed_key_is_never_shown_and_the_file_is_private(tmp_path):
    key = "AIza" + "Q" * 35
    out, code, timed_out = _run(tmp_path, ["key", "gemini"], [("typing is hidden", key + "\r")])
    assert not timed_out and code == 0, out[-400:]
    assert key not in out
    kf = tmp_path / "cfg" / "env"
    assert stat.S_IMODE(kf.stat().st_mode) == 0o600
    assert key in kf.read_text()
    assert not [p for p in (tmp_path / "home").iterdir() if p.name.startswith(".")]  # no shell file written


def test_skip_for_now_is_remembered_on_a_terminal(tmp_path):
    out, code, timed_out = _run(tmp_path, ["setup"], [("choose 1, 2 or 3", "3\r")])
    assert not timed_out and code == 0, out[-400:]
    assert (tmp_path / "data" / "setup-done").read_text().strip() == "skipped"
