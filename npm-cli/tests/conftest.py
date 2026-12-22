import os
import shutil
import tempfile
from pathlib import Path

import pytest

_REAL_REPOS = Path(os.path.expanduser("~")) / ".local" / "share" / "clogem" / "state" / "repos"
_BEFORE = {}
_PKG_DIR = Path(__file__).resolve().parents[1]
_PDF_DIRS = (_PKG_DIR, _PKG_DIR.parent)


def _pdfs():
    found = set()
    for d in _PDF_DIRS:
        try:
            found.update(d.glob("clogem-output*.pdf"))
        except OSError:
            pass
    return found


def _count():
    try:
        return len(list(_REAL_REPOS.iterdir()))
    except OSError:
        return None


_REAL_CONFIG = Path(os.path.expanduser("~")) / ".config" / "clogem"


def _config_snapshot():
    try:
        return sorted((str(p), p.stat().st_mtime_ns) for p in _REAL_CONFIG.rglob("*"))
    except OSError:
        return None


def pytest_sessionstart(session):
    _BEFORE["n"] = _count()
    _BEFORE["pdfs"] = _pdfs()
    _BEFORE["config"] = _config_snapshot()


def pytest_sessionfinish(session, exitstatus):
    new_pdfs = sorted(_pdfs() - _BEFORE.get("pdfs", set()))
    if new_pdfs:
        print("\nPDF OUTPUT LEAK: tests left new files: " + ", ".join(str(p) for p in new_pdfs))
        session.exitstatus = 1
    if _config_snapshot() != _BEFORE.get("config"):
        print(f"\nISOLATION FAILURE: tests changed the real config folder {_REAL_CONFIG}")
        session.exitstatus = 1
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
    # User-level settings and the key file never touch the developer's real ~/.config/clogem.
    monkeypatch.setenv("CLOGEM_CONFIG_DIR", os.path.join(home, "config"))
    # No network calls from doctor or setup checks inside tests.
    monkeypatch.setenv("CLOGEM_DOCTOR_OFFLINE", "1")
    pdf_dir = os.path.join(home, "pdf-output")
    os.makedirs(pdf_dir, exist_ok=True)
    monkeypatch.setenv("CLOGEM_PDF_OUTPUT_DIR", pdf_dir)
    # Code under test (god_mode_main) sets this straight in os.environ; it must not reach later tests.
    monkeypatch.delenv("CLOGEM_GOD_MODE", raising=False)
    yield
    os.environ.pop("CLOGEM_GOD_MODE", None)
    shutil.rmtree(home, ignore_errors=True)
