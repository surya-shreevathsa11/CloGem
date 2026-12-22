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


_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".mypy_cache", ".ruff_cache", ".venv", "venv"}


def _tree_snapshot():
    """Every file in the package folder (tracked or ignored), except caches that Python and pytest manage."""
    found = {}
    for root, dirs, files in os.walk(_PKG_DIR):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.endswith(".egg-info")]
        for name in files:
            if name.endswith(".pyc"):
                continue
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            found[os.path.relpath(path, _PKG_DIR)] = (st.st_size, st.st_mtime_ns)
    return found


def pytest_sessionstart(session):
    _BEFORE["n"] = _count()
    _BEFORE["pdfs"] = _pdfs()
    _BEFORE["config"] = _config_snapshot()
    _BEFORE["tree"] = _tree_snapshot()


def pytest_sessionfinish(session, exitstatus):
    new_pdfs = sorted(_pdfs() - _BEFORE.get("pdfs", set()))
    if new_pdfs:
        print("\nPDF OUTPUT LEAK: tests left new files: " + ", ".join(str(p) for p in new_pdfs))
        session.exitstatus = 1
    before_tree, after_tree = _BEFORE.get("tree", {}), _tree_snapshot()
    added = sorted(set(after_tree) - set(before_tree))
    if added:
        print("\nREPO LEAK: tests left new files in the package folder: " + ", ".join(added[:10]))
        session.exitstatus = 1
    # The developer's own memory and history files must not even be touched.
    changed = sorted(p for p in ("memory.json", os.path.join(".clogem", "session-history.jsonl"))
                     if p in before_tree and after_tree.get(p) != before_tree[p])
    if changed:
        print("\nREPO LEAK: tests modified: " + ", ".join(changed))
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
    # Turn traces default to .clogem/logs inside the working directory, which for some tests is this
    # repository. Send them to the test's own folder (the CLI subprocesses inherit it).
    monkeypatch.setenv("CLOGEM_LOG_DIR", os.path.join(home, "logs"))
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
