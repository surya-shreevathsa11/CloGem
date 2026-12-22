"""The Clogem key file: provider API keys kept in one private file.

``~/.config/clogem/env`` (see ``core.paths.config_dir``) holds ``NAME=value`` lines. The
file is created with mode 0600 inside a 0700 folder, permissions are checked and repaired
every time it is read, and only a fixed list of names is ever accepted. Variables already
set in the environment always win over the file. Keys are never printed back in full.
"""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, MutableMapping, Optional, Union

from clogem.core.paths import config_dir

_PathLike = Union[str, "os.PathLike[str]"]

KEY_NAMES = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "XAI_API_KEY",
)
ALLOWED_NAMES = frozenset(KEY_NAMES) | {"CLOGEM_GEMINI_BACKEND"}


def key_file_path(
    environ: Optional[MutableMapping[str, str]] = None, home: Optional[Path] = None
) -> Path:
    return config_dir(home, environ) / "env"


def _unquote(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    return raw


def read_values(path: Optional[_PathLike] = None) -> Dict[str, str]:
    """Known ``NAME=value`` lines from the file. Anything else in it is ignored."""
    p = Path(path) if path is not None else key_file_path()
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return {}
    out: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, raw = line.split("=", 1)
        name = name.strip()
        if name in ALLOWED_NAMES and raw.strip():
            out[name] = _unquote(raw.strip())
    return out


def permission_problems(path: Optional[_PathLike] = None) -> List[str]:
    p = Path(path) if path is not None else key_file_path()
    problems: List[str] = []
    try:
        if p.exists() and stat.S_IMODE(p.stat().st_mode) & 0o077:
            problems.append(f"{p} is readable by others (mode {oct(stat.S_IMODE(p.stat().st_mode))})")
        if p.parent.exists() and stat.S_IMODE(p.parent.stat().st_mode) & 0o077:
            problems.append(
                f"{p.parent} is readable by others (mode {oct(stat.S_IMODE(p.parent.stat().st_mode))})"
            )
    except OSError:
        pass
    return problems


def repair_permissions(path: Optional[_PathLike] = None) -> bool:
    """Set the file to 0600 and its folder to 0700. Returns True when something was changed."""
    p = Path(path) if path is not None else key_file_path()
    changed = False
    for target, mode in ((p, 0o600), (p.parent, 0o700)):
        try:
            if target.exists() and stat.S_IMODE(target.stat().st_mode) != mode:
                os.chmod(target, mode)
                changed = True
        except OSError:
            pass
    return changed


def write_values(path: _PathLike, values: Dict[str, str]) -> None:
    p = Path(path)
    for name, value in values.items():
        if name not in ALLOWED_NAMES:
            raise ValueError(f"{name} is not a setting Clogem keeps in its key file")
        if "\n" in value or "\r" in value or "\x00" in value:
            raise ValueError(f"{name} must be a single line")
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    body = "# Clogem keys. Keep this file private; do not commit or share it.\n" + "".join(
        f"{k}={v}\n" for k, v in sorted(values.items())
    )
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".env-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_value(name: str, value: str, path: Optional[_PathLike] = None) -> None:
    p = Path(path) if path is not None else key_file_path()
    if name not in ALLOWED_NAMES:
        raise ValueError(f"{name} is not a setting Clogem keeps in its key file")
    values = read_values(p)
    values[name] = value
    write_values(p, values)


def remove_value(name: str, path: Optional[_PathLike] = None) -> bool:
    p = Path(path) if path is not None else key_file_path()
    values = read_values(p)
    if name not in values:
        return False
    del values[name]
    write_values(p, values)
    return True


@dataclass
class LoadResult:
    loaded: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    repaired: bool = False


def load_into_environ(
    environ: MutableMapping[str, str], path: Optional[_PathLike] = None
) -> LoadResult:
    """Copy saved values into ``environ`` for names that are not already set there."""
    p = Path(path) if path is not None else key_file_path(environ)
    result = LoadResult()
    if not p.exists():
        return result
    problems = permission_problems(p)
    if problems:
        result.repaired = repair_permissions(p)
        result.warnings = [
            f"{x}; permissions were tightened to owner-only." if result.repaired
            else f"{x}; could not tighten them, run: chmod 600 {p}"
            for x in problems
        ]
    for name, value in read_values(p).items():
        if not str(environ.get(name, "")).strip():
            environ[name] = value
            result.loaded.append(name)
    return result
