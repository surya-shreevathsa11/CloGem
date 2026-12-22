"""Keys that older versions of ``clogem setup`` wrote into shell startup files.

Setup used to add a ``# >>> clogem setup >>>`` block of ``export`` lines to one of the user's
shell files. Keys now live in the Clogem key file, so this module finds those old blocks, reads
the values and removes the block (after a backup) once they have been moved.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import time
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from clogem.core.keystore import ALLOWED_NAMES

BEGIN = "# >>> clogem setup >>>"
END = "# <<< clogem setup <<<"
# Some earlier versions closed the block with ">>>" as well. Both forms are recognised.
_END_LINE = re.compile(r"^[ \t]*# <<< clogem setup (?:<<<|>>>)[ \t]*$", re.M)


def _split_block(text: str):
    """``(before, body, after)`` for the old block, or None when there is no complete block."""
    start = text.find(BEGIN)
    if start < 0:
        return None
    end = _END_LINE.search(text, start + len(BEGIN))
    if end is None:
        return None
    return text[:start], text[start + len(BEGIN):end.start()], text[end.end():]

# Written by setup before the first-build prompt existed. It was never an answer from the user.
_DROPPED = {"CLOGEM_AUTO_PERMISSIONS"}


def rc_candidates(home: Path) -> List[Path]:
    """Every shell startup file an older setup could have written to."""
    names = (
        ".zshrc", ".zprofile", ".bashrc", ".bash_profile", ".profile",
        ".config/fish/conf.d/clogem.fish", ".config/fish/config.fish",
    )
    return [home / n for n in names]


def parse_block(text: str) -> Dict[str, str]:
    parts = _split_block(text)
    if parts is None:
        return {}
    body = parts[1]
    values: Dict[str, str] = {}
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("export ") and "=" in line:
            key, raw = line[len("export "):].split("=", 1)
            try:
                parsed = shlex.split(raw) if raw else []
            except ValueError:
                parsed = [raw.strip("'\"")]
            values[key.strip()] = parsed[0] if parsed else ""
        elif line.startswith("set -gx ") or line.startswith("set -x "):
            parts = line.split(None, 3)
            if len(parts) == 4:
                values[parts[2]] = parts[3].strip("'\"")
    return values


def legacy_blocks(home: Path) -> Dict[Path, Dict[str, str]]:
    """Files that still hold an old Clogem block, with the values found in each."""
    found: Dict[Path, Dict[str, str]] = {}
    for path in rc_candidates(home):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if _split_block(text) is not None:
            found[path] = parse_block(text)
    return found


def usable_values(values: Mapping[str, str]) -> Dict[str, str]:
    """The part of an old block that moves to the key file."""
    return {
        k: v for k, v in values.items()
        if k in ALLOWED_NAMES and k not in _DROPPED and str(v).strip()
    }


def merged_legacy_values(home: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for _path, values in legacy_blocks(home).items():
        for k, v in usable_values(values).items():
            out.setdefault(k, v)
    return out


def strip_block(text: str) -> str:
    parts = _split_block(text)
    if parts is None:
        return text
    pre, _old, post = parts
    if post.startswith("\n"):
        post = post[1:]
    return (pre.rstrip("\n") + ("\n" if pre.strip() else "") + post.lstrip("\n")) if (pre.strip() or post.strip()) else ""


def remove_block(path: Path, *, now: Optional[float] = None) -> Optional[Path]:
    """Remove the Clogem block from ``path`` after saving ``path.clogem-backup-<time>``. Returns the backup."""
    text = path.read_text(encoding="utf-8")
    if _split_block(text) is None:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    backup = path.with_name(f"{path.name}.clogem-backup-{stamp}")
    shutil.copy2(path, backup)
    try:
        os.chmod(backup, 0o600)
    except OSError:
        pass
    path.write_text(strip_block(text), encoding="utf-8")
    return backup
