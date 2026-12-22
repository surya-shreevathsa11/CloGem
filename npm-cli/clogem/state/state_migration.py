from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import List, Union

from clogem.core.logging_utils import get_logger
from clogem.core.paths import ensure_private_dir

_log = get_logger(__name__)

_PathLike = Union[str, "os.PathLike[str]"]


def migrate_legacy_state(legacy_root: _PathLike, state: _PathLike) -> List[str]:
    """Copy memory.json and the session journal from the old in-app location.

    The legacy file is renamed to ``<name>.migrated``. An existing destination
    always wins. Never raises.
    """
    legacy = Path(legacy_root)
    dest_dir = Path(state)
    pairs = (
        (legacy / "memory.json", dest_dir / "memory.json"),
        (legacy / ".clogem" / "session-history.jsonl", dest_dir / "session-history.jsonl"),
    )
    migrated: List[str] = []
    for src, dst in pairs:
        try:
            if dst.exists() or not src.is_file():
                continue
            ensure_private_dir(dest_dir)
            shutil.copy2(src, dst)
            src.rename(src.with_name(src.name + ".migrated"))
            migrated.append(dst.name)
        except Exception as exc:  # noqa: BLE001 - migration must never break startup
            _log.debug("state migration of %s failed: %s", src, exc)
    return migrated
