from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path
from typing import Mapping, Optional, Union

_PathLike = Union[str, "os.PathLike[str]"]


def data_root(
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> Path:
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    plat = sys.platform if platform is None else platform
    override = (env.get("CLOGEM_HOME") or "").strip()
    if override:
        return Path(override).expanduser()
    if plat.startswith("win"):
        base = env.get("LOCALAPPDATA") or env.get("APPDATA") or str(home / "AppData" / "Local")
        return Path(base) / "clogem"
    if plat == "darwin":
        return home / "Library" / "Application Support" / "clogem"
    return home / ".local" / "share" / "clogem"


def config_dir(
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> Path:
    """Where user-level settings and the key file live (not the data folder)."""
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    plat = sys.platform if platform is None else platform
    override = (env.get("CLOGEM_CONFIG_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    if plat.startswith("win"):
        base = env.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(base) / "clogem"
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    if xdg:
        return Path(xdg).expanduser() / "clogem"
    return home / ".config" / "clogem"


def state_dir(
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> Path:
    return data_root(home, environ, platform) / "state"


def repo_state_dir(
    repo_root: _PathLike,
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    platform: Optional[str] = None,
) -> Path:
    digest = hashlib.sha256(os.path.realpath(os.fspath(repo_root)).encode("utf-8")).hexdigest()[:16]
    return state_dir(home, environ, platform) / "repos" / digest


def ensure_private_dir(path: _PathLike) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(p, 0o700)
    except (OSError, NotImplementedError):
        pass
    return p


def ensure_project_clogem_dir(project_clogem_dir: _PathLike) -> Path:
    """Create a project's .clogem directory with a .gitignore that ignores everything."""
    p = Path(project_clogem_dir)
    p.mkdir(parents=True, exist_ok=True)
    gitignore = p / ".gitignore"
    if not gitignore.exists():
        try:
            gitignore.write_text("*\n", encoding="utf-8")
        except OSError:
            pass
    return p
