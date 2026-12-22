"""``clogem install vector|visual``: optional features, installed into Clogem's private environment.

The packages go through the venv's own ``python -m pip``, so the system Python is never touched. What
was installed is recorded so ``clogem doctor`` can say when an update left a feature behind.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from clogem.core.redact import redact_text

_FALLBACK_VECTOR = ["lancedb>=0.8.0", "sentence-transformers>=2.7.0", "numpy>=1.24.0", "pyarrow>=14.0.0"]

FEATURES = {
    "vector": {
        "label": "Vector search (RAG)",
        "size": "about 1 GB, because it includes PyTorch for the embedding model",
        "module": "lancedb",
        "remove": ["lancedb", "sentence-transformers"],
    },
    "visual": {
        "label": "Visual review",
        "size": "about 300 MB (the Playwright package and the Chromium browser)",
        "module": "playwright",
        "remove": ["playwright"],
    },
}


@dataclass
class RunOutcome:
    code: int
    output: str = ""


Runner = Callable[..., RunOutcome]


def vector_requirements() -> List[str]:
    """The ``vector`` extra, read from the installed package's own metadata."""
    try:
        from importlib.metadata import requires

        found = []
        for req in requires("clogem") or []:
            if "extra" in req and re.search(r"extra\s*==\s*['\"]vector['\"]", req):
                found.append(req.split(";")[0].strip())
        if found:
            return found
    except Exception:  # noqa: BLE001 - fall back to the known list
        pass
    return list(_FALLBACK_VECTOR)


def in_private_env() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def _can_import(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _default_runner(argv: Sequence[str], log=None) -> RunOutcome:
    try:
        proc = subprocess.run(list(argv), capture_output=True, text=True)
    except OSError as e:
        return RunOutcome(127, str(e))
    out = (proc.stdout or "") + (proc.stderr or "")
    if log is not None:
        log.write(f"$ {' '.join(argv)}\nexit {proc.returncode}\n{redact_text(out)}\n")
    return RunOutcome(proc.returncode, out)


# ---------------------------------------------------------------- what was installed
def _features_path(state_dir: Path) -> Path:
    return Path(state_dir) / "features.json"


def recorded_features(state_dir: Path) -> List[str]:
    try:
        data = json.loads(_features_path(state_dir).read_text(encoding="utf-8"))
        return [x for x in data.get("features", []) if x in FEATURES]
    except (OSError, ValueError, AttributeError):
        return []


def _record(state_dir: Path, names: List[str]) -> None:
    path = _features_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".features-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "features": sorted(set(names))}, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def missing_after_update(state_dir: Path, can_import: Callable[[str], bool] = _can_import) -> List[str]:
    """Features that were installed before but cannot be imported now (a new version has a fresh environment)."""
    return [n for n in recorded_features(state_dir) if not can_import(FEATURES[n]["module"])]


# ---------------------------------------------------------------- install and remove
def run_install(
    name: str,
    *,
    remove: bool = False,
    assume_yes: bool = False,
    python: Optional[str] = None,
    in_venv: Optional[bool] = None,
    tty: Optional[bool] = None,
    state_dir: Optional[Path] = None,
    runner: Optional[Runner] = None,
    ask: Optional[Callable[[str], str]] = None,
    say: Optional[Callable[[str], None]] = None,
    can_import: Optional[Callable[[str], bool]] = None,
) -> int:
    """Returns 0 on success, 1 when declined or failed, 2 when refused or misused."""
    speak = say or print
    py = python or sys.executable
    private = in_private_env() if in_venv is None else in_venv
    interactive = (sys.stdin.isatty() if tty is None else tty)
    check = can_import or _can_import
    run = runner or _default_runner
    if state_dir is None:
        from clogem.core.paths import state_dir as _state_dir

        state_dir = _state_dir()
    state_dir = Path(state_dir)

    spec = FEATURES.get(name)
    if spec is None:
        speak(f"Unknown feature {name!r}. Use: clogem install vector   or   clogem install visual")
        return 2
    if not private:
        speak(
            "This Python is not a private environment, so Clogem will not install packages into it. "
            "Use the npm install (clogem manages its own environment), or install them yourself with your own pip."
        )
        return 2

    verb = "Remove" if remove else "Install"
    speak(f"{verb} {spec['label']} in Clogem's private environment ({sys.prefix if in_venv is None else '/venv'}).")
    if not remove:
        speak(f"It downloads {spec['size']}. Your system Python is not touched.")
    if not assume_yes:
        if not interactive:
            speak("There is no terminal to confirm on. Run it again with --yes to go ahead.")
            return 2
        if (ask or input)(f"{verb} {spec['label']} now? [y/N] ").strip().lower() not in ("y", "yes"):
            speak("Nothing was changed.")
            return 1

    log_path = state_dir / "logs" / "feature-install.log"
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    ok = True
    with open(log_path, "a", encoding="utf-8") as log:
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass
        if remove:
            speak("[1/1] Removing the packages...")
            outcome = run([py, "-m", "pip", "uninstall", "-y", *spec["remove"]], log)
            ok = outcome.code == 0
        else:
            reqs = vector_requirements() if name == "vector" else ["playwright"]
            speak("[1/2] Installing the packages (this can take several minutes)..." if name == "visual"
                  else "[1/1] Installing the packages (this can take several minutes)...")
            outcome = run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", *reqs], log)
            ok = outcome.code == 0
            if ok and name == "visual":
                speak("[2/2] Downloading the Chromium browser...")
                outcome = run([py, "-m", "playwright", "install", "chromium"], log)
                ok = outcome.code == 0
    if not ok:
        tail = redact_text("\n".join(outcome.output.strip().splitlines()[-4:]))
        if tail:
            speak(tail)
        speak(f"That did not finish. Nothing was recorded as installed. Full output: {log_path}")
        return 1

    names = recorded_features(state_dir)
    if remove:
        _record(state_dir, [n for n in names if n != name])
        speak(f"Removed {spec['label']}. Shared libraries such as numpy and pyarrow stay, because other parts of Clogem may use them.")
        if name == "visual":
            speak("The downloaded browser stays in ~/.cache/ms-playwright; delete that folder to reclaim the space.")
        return 0
    if not check(spec["module"]):
        speak(f"The packages installed but {spec['module']} could not be imported. See {log_path}")
        return 1
    _record(state_dir, names + [name])
    speak(f"{spec['label']} is installed. It is used the next time you start Clogem (run: clogem doctor to confirm).")
    return 0
