"""The report printed by ``clogem --version`` and ``clogem version``."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Mapping, Optional


def installed_version() -> str:
    try:
        from importlib.metadata import version

        return version("clogem")
    except Exception:  # noqa: BLE001 - a source checkout may not be installed
        return "unknown"


def version_report(env: Optional[Mapping[str, str]] = None, installed_version: Optional[str] = None) -> List[str]:
    """CLI version, Python version, where Clogem is installed and where its state lives.

    Only reads paths; it creates nothing, so it is safe to run before anything is set up.
    """
    from clogem.core.paths import state_dir

    environ = os.environ if env is None else env
    ver = installed_version if installed_version is not None else globals()["installed_version"]()
    package_dir = Path(__file__).resolve().parents[1]
    py = sys.version.split()[0]
    return [
        f"clogem {ver}",
        f"python {py} ({sys.executable})",
        f"installed at {package_dir}",
        f"state: {state_dir(environ=environ)}",
    ]
