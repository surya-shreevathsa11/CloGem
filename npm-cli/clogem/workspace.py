from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional, Union


def is_plausible_project_root(
    path: Union[str, "os.PathLike[str]"], home: Optional[Union[str, "os.PathLike[str]"]] = None
) -> bool:
    """False for the filesystem root, the home directory, and non-git directories."""
    try:
        p = Path(path).resolve()
        h = Path(home).resolve() if home is not None else Path.home().resolve()
    except (OSError, RuntimeError):
        return False
    if p == Path(p.anchor) or p == h or not p.is_dir():
        return False
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            cwd=str(p),
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and proc.stdout.strip() == "true"
