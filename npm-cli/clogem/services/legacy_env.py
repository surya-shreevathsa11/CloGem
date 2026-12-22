"""Keys that older versions of ``clogem setup`` wrote into shell startup files.

Setup used to add a ``# >>> clogem setup >>>`` block of ``export`` lines to one of the user's
shell files. Keys now live in the Clogem key file, so this module finds those old blocks, reads
the values and removes the block (after a backup) once they have been moved.
"""

from __future__ import annotations

import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from clogem.core.keystore import ALLOWED_NAMES

BEGIN = "# >>> clogem setup >>>"
END = "# <<< clogem setup <<<"

# Written by setup before the first-build prompt existed. It was never an answer from the user.
_DROPPED = {"CLOGEM_AUTO_PERMISSIONS"}


def rc_candidates(home: Path) -> List[Path]:
    """Every shell startup file an older setup could have written to."""
    names = (
        ".zshrc", ".zprofile", ".bashrc", ".bash_profile", ".profile",
        ".config/fish/conf.d/clogem.fish", ".config/fish/config.fish",
        "Documents/PowerShell/Microsoft.PowerShell_profile.ps1",
        "Documents/WindowsPowerShell/Microsoft.PowerShell_profile.ps1",
    )
    return [home / n for n in names]


def parse_block(text: str) -> Dict[str, str]:
    if BEGIN not in text or END not in text:
        return {}
    body = text.split(BEGIN, 1)[1].split(END, 1)[0]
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
        elif line.lower().startswith("$env:") and "=" in line:
            left, right = line.split("=", 1)
            raw = right.strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
                raw = raw[1:-1].replace("''", "'") if raw[0] == "'" else raw[1:-1]
            values[left.split(":", 1)[1].strip()] = raw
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
        values = parse_block(text)
        if BEGIN in text and END in text:
            found[path] = values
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
    if BEGIN not in text or END not in text:
        return text
    pre, rest = text.split(BEGIN, 1)
    _old, post = rest.split(END, 1)
    if post.startswith("\n"):
        post = post[1:]
    return (pre.rstrip("\n") + ("\n" if pre.strip() else "") + post.lstrip("\n")) if (pre.strip() or post.strip()) else ""


def remove_block(path: Path, *, now: Optional[float] = None) -> Optional[Path]:
    """Remove the Clogem block from ``path`` after saving ``path.clogem-backup-<time>``. Returns the backup."""
    text = path.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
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
