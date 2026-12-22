import threading
import time

import pytest

from clogem.core.filelock import FileLock


def test_mutual_exclusion_across_threads(tmp_path):
    path = str(tmp_path / "x.lock")
    inside = {"n": 0, "max": 0}
    guard = threading.Lock()

    def work():
        with FileLock(path, timeout=10):
            with guard:
                inside["n"] += 1
                inside["max"] = max(inside["max"], inside["n"])
            time.sleep(0.05)
            with guard:
                inside["n"] -= 1

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert inside["max"] == 1


def test_timeout_raises(tmp_path):
    path = str(tmp_path / "x.lock")
    with FileLock(path, timeout=5):
        with pytest.raises(TimeoutError):
            with FileLock(path, timeout=0.2):
                pass


def test_released_on_exception(tmp_path):
    path = str(tmp_path / "x.lock")
    with pytest.raises(RuntimeError):
        with FileLock(path, timeout=1):
            raise RuntimeError("boom")
    with FileLock(path, timeout=0.5):
        pass


def test_excl_fallback_and_stale_cleanup(tmp_path, monkeypatch):
    import clogem.core.filelock as fl

    monkeypatch.setattr(fl, "_HAS_FCNTL", False)
    path = tmp_path / "y.lock"
    path.write_text("old")
    import os

    old = time.time() - 1000
    os.utime(path, (old, old))
    with FileLock(str(path), timeout=1, stale_after=10):
        assert path.exists()
        with pytest.raises(TimeoutError):
            with FileLock(str(path), timeout=0.2, stale_after=10):
                pass
    assert not path.exists()


def test_excl_fallback_sleeps_when_mtime_fails(tmp_path, monkeypatch):
    import clogem.core.filelock as fl

    monkeypatch.setattr(fl, "_HAS_FCNTL", False)
    path = tmp_path / "z.lock"
    path.write_text("held")
    calls = {"n": 0}

    def bad_mtime(_p):
        calls["n"] += 1
        raise OSError("gone")

    monkeypatch.setattr(fl.os.path, "getmtime", bad_mtime)
    with pytest.raises(TimeoutError):
        FileLock(str(path), timeout=0.3).acquire()
    assert calls["n"] < 50
