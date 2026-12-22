from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Union

PathLike = Union[str, "os.PathLike[str]"]

MAX_ROOT_ENTRIES = 5000

_SYSTEM_DIRS = frozenset(
    {
        "/", "/home", "/Users", "/mnt", "/tmp", "/var/tmp", "/etc", "/usr", "/bin", "/sbin",
        "/lib", "/lib64", "/var", "/opt", "/srv", "/boot", "/dev", "/proc", "/sys", "/root",
        "/Library", "/System", "/Applications",
    }
)
_SYSTEM_PREFIXES = ("/proc", "/sys", "/dev", "/boot")


@dataclass(frozen=True)
class Workspace:
    root: str
    kind: str  # "git" | "plain" | "restricted"
    reason: str
    launch_dir: str

    def describe(self) -> str:
        if self.kind == "git":
            return f"Workspace: {self.root}"
        if self.kind == "plain":
            return f"Workspace: {self.root} (not a git repository)"
        return (
            f"Warning: {self.root} is a restricted folder ({self.reason}). Clogem will not read or "
            "write project files here; chat and explicit @file mentions still work. Start Clogem "
            "from a project folder or pass --workspace PATH."
        )


def _git_toplevel(d: str) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=d,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = proc.stdout.strip()
    if proc.returncode != 0 or not out:
        return None
    return out


def _entry_count_exceeds(d: str, limit: int) -> bool:
    n = 0
    try:
        with os.scandir(d) as it:
            for _ in it:
                n += 1
                if n > limit:
                    return True
    except OSError:
        return False
    return False


def _restricted_reason(root: str, home: Optional[str]) -> Optional[str]:
    real = os.path.realpath(root)
    if home and real == os.path.realpath(home):
        return "your home directory"
    if real == os.path.realpath(Path(real).anchor or "/"):
        return "a filesystem root"
    for cand in (real, os.path.abspath(root)):
        norm = cand.rstrip("/") or "/"
        if norm in _SYSTEM_DIRS:
            return "a system directory"
        for pre in _SYSTEM_PREFIXES:
            if norm == pre or norm.startswith(pre + "/"):
                return "a system directory"
    if _entry_count_exceeds(real, MAX_ROOT_ENTRIES):
        return f"more than {MAX_ROOT_ENTRIES} entries"
    return None


def resolve_workspace(
    launch_dir: Optional[PathLike] = None,
    *,
    explicit: Optional[PathLike] = None,
    home: Optional[PathLike] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Workspace:
    env = os.environ if environ is None else environ
    launch = os.path.abspath(str(launch_dir)) if launch_dir is not None else os.getcwd()
    home_s = str(home) if home is not None else (env.get("HOME") or str(Path.home()))
    chosen = str(explicit) if explicit else (env.get("CLOGEM_WORKSPACE") or "")
    start = launch
    if chosen:
        if chosen == "~" or chosen.startswith("~/"):
            chosen = home_s + chosen[1:]
        start = os.path.abspath(chosen)
        if not os.path.isdir(start):
            raise ValueError(f"Workspace path is not an existing directory: {chosen}")
    top = _git_toplevel(start)
    root = os.path.abspath(top) if top else start
    reason = _restricted_reason(root, home_s)
    if reason:
        return Workspace(root, "restricted", reason, launch)
    if top:
        return Workspace(root, "git", "git work tree", launch)
    return Workspace(root, "plain", "not a git repository", launch)


def is_plausible_project_root(path: PathLike, home: Optional[PathLike] = None) -> bool:
    """False for restricted folders and non-git directories."""
    try:
        p = Path(path).resolve()
        if not p.is_dir():
            return False
        w = resolve_workspace(p, home=home if home is not None else Path.home())
    except (OSError, RuntimeError, ValueError):
        return False
    return w.kind == "git"
