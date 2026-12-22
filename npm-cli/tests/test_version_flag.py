from __future__ import annotations

import os
import subprocess
import sys

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_version_flag_prints_and_exits_quickly_without_starting_a_session(tmp_path):
    env = dict(os.environ, PYTHONPATH=PKG, CLOGEM_HOME=str(tmp_path / "d"), CLOGEM_CONFIG_DIR=str(tmp_path / "c"))
    proc = subprocess.run([sys.executable, "-m", "clogem.cli", "--version"], capture_output=True, text=True,
                          env=env, cwd=str(tmp_path), timeout=60, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines()[0].startswith("clogem ") and len(proc.stdout.splitlines()[0].split()) == 2
    assert not (tmp_path / "d" / "state").exists()  # nothing was created: it exited before start-up work
