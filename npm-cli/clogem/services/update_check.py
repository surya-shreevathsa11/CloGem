"""A once-a-day notice that a newer Clogem exists. It never blocks start and never runs without a terminal."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Mapping, Optional

DAY = 24 * 3600
REGISTRY_URL = "https://registry.npmjs.org/@shywolf%2fclogem/latest"
_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")


def _parts(text: str):
    core, _, pre = str(text).strip().lstrip("v").partition("-")
    return tuple(int(x) if x.isdigit() else 0 for x in core.split(".")), pre


def is_newer(candidate: str, current: str) -> bool:
    (a, pre_a), (b, pre_b) = _parts(candidate), _parts(current)
    if a != b:
        return a > b
    if pre_a == pre_b:
        return False
    return not pre_a and bool(pre_b)  # a release is newer than its own prerelease


def fetch_latest_from_registry(timeout: float = 3.0) -> str:
    req = urllib.request.Request(REGISTRY_URL, headers={"Accept": "application/json", "User-Agent": "clogem-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        version = str(json.loads(resp.read(20000).decode("utf-8")).get("version", ""))
    if not _VERSION.match(version):
        raise ValueError("unexpected version from the registry")
    return version


def run_in_background(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, name="clogem-update-check", daemon=True).start()


def _cache_path(state_dir: Path) -> Path:
    return Path(state_dir) / "update-check.json"


def _load(state_dir: Path) -> dict:
    try:
        data = json.loads(_cache_path(state_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state_dir: Path, data: dict) -> None:
    path = _cache_path(state_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".update-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        pass  # a notice is never worth an error


def check(
    *,
    state_dir: Path,
    current: str,
    tty: bool,
    env: Mapping[str, str],
    now: Callable[[], float] = time.time,
    fetch_latest: Callable[[], str] = fetch_latest_from_registry,
    background: Callable[[Callable[[], None]], None] = run_in_background,
) -> Optional[str]:
    """Return the one-line notice to print now, or None. Refreshes the cache in the background once a day.

    The notice always comes from the cache, so start never waits for the network: a new version is
    announced on the start after the first refresh.
    """
    if not tty or str(env.get("CLOGEM_NO_UPDATE_CHECK", "")).strip().lower() in ("1", "true", "yes", "on"):
        return None
    state_dir = Path(state_dir)
    cache = _load(state_dir)
    t = now()

    if t - float(cache.get("checked_at", 0) or 0) >= DAY:
        def refresh() -> None:
            fresh = dict(_load(state_dir))
            fresh["checked_at"] = now()
            try:
                fresh["latest"] = fetch_latest()
            except Exception:  # noqa: BLE001 - offline, proxy, registry down: try again tomorrow
                pass
            _save(state_dir, fresh)

        background(refresh)

    latest = cache.get("latest")
    if latest and is_newer(str(latest), current) and t - float(cache.get("notified_at", 0) or 0) >= DAY:
        _save(state_dir, {**_load(state_dir), "notified_at": t})
        return f"clogem {latest} is available (you have {current}). Run: clogem update"
    return None
