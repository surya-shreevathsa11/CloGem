"""A real pack, install and first run in a throwaway HOME (#70). Slow, so it runs in CI and on request.

    CLOGEM_RUN_SMOKE=1 python -m pytest tests/test_smoke_install.py -q
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOGEM_RUN_SMOKE") or not shutil.which("npm"),
    reason="set CLOGEM_RUN_SMOKE=1 (needs npm and network for the first-run install)",
)


def test_pack_install_setup_doctor_update_check_uninstall():
    proc = subprocess.run([sys.executable, str(PKG / "scripts" / "smoke_install.py")], capture_output=True, text=True,
                          timeout=1500)
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-1000:]
    assert "smoke install passed" in proc.stdout
