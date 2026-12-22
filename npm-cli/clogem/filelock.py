"""Small cross-process lock: flock on POSIX, O_EXCL lock file elsewhere."""

from __future__ import annotations

import os
import threading
import time
from typing import Optional

try:
    import fcntl

    _HAS_FCNTL = True
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]
    _HAS_FCNTL = False

_POLL = 0.05
# flock is per open-file-description, but threads in one process also need
# exclusion on platforms/filesystems where it is not; serialise them here.
_THREAD_LOCKS: dict = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: str) -> threading.Lock:
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(path, threading.Lock())


class FileLock:
    def __init__(self, path: str, timeout: float = 30.0, stale_after: float = 600.0) -> None:
        self.path = os.path.abspath(path)
        self.timeout = timeout
        self.stale_after = stale_after
        self._fd: Optional[int] = None
        self._tlock = _thread_lock(self.path)
        self._excl = False

    def acquire(self) -> None:
        deadline = time.monotonic() + self.timeout
        if not self._tlock.acquire(timeout=max(0.0, self.timeout)):
            raise TimeoutError(f"Timed out waiting for lock {self.path}")
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            if _HAS_FCNTL:
                self._acquire_flock(deadline)
            else:
                self._acquire_excl(deadline)
        except BaseException:
            self._tlock.release()
            raise

    def _acquire_flock(self, deadline: float) -> None:
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                self._excl = False
                return
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(fd)
                    raise TimeoutError(f"Timed out waiting for lock {self.path}")
                time.sleep(_POLL)

    def _acquire_excl(self, deadline: float) -> None:
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                self._fd = fd
                self._excl = True
                return
            except FileExistsError:
                try:
                    age = time.time() - os.path.getmtime(self.path)
                    if age > self.stale_after:
                        os.unlink(self.path)
                        continue
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for lock {self.path}")
                    time.sleep(_POLL)
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for lock {self.path}")
                time.sleep(_POLL)

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if self._excl:
                try:
                    os.unlink(self.path)
                except OSError:
                    pass
            elif _HAS_FCNTL:
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        finally:
            self._tlock.release()

    def __enter__(self) -> "FileLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
