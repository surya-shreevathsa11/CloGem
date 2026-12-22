import os
import shutil
import tempfile
from pathlib import Path

import pytest

_REAL_REPOS = Path(os.path.expanduser("~")) / ".local" / "share" / "clogem" / "state" / "repos"
_BEFORE = {}


def _count():
    try:
        return len(list(_REAL_REPOS.iterdir()))
    except OSError:
        return None


def pytest_sessionstart(session):
    _BEFORE["n"] = _count()


def pytest_sessionfinish(session, exitstatus):
    before, after = _BEFORE.get("n"), _count()
    if before is None or after is None:
        return
    if after > before:
        print(
            f"\nISOLATION FAILURE: tests leaked {after - before} dirs into {_REAL_REPOS}"
        )
        session.exitstatus = 1


@pytest.fixture(autouse=True)
def _isolated_clogem_state(monkeypatch):
    """Point Clogem's data root at a throwaway dir and disable legacy migration."""
    home = tempfile.mkdtemp(prefix="clogem-test-home-")
    monkeypatch.setenv("CLOGEM_HOME", home)
    monkeypatch.setenv("CLOGEM_LEGACY_STATE_DIR", "")
    yield
    shutil.rmtree(home, ignore_errors=True)
