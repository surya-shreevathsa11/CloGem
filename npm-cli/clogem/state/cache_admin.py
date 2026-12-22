from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Tuple, Union

from clogem.core.paths import repo_state_dir, state_dir

_PathLike = Union[str, "os.PathLike[str]"]

STORE_NAMES = ("vector", "symbols", "logs", "history", "memory", "model")
ALL_TARGETS = ("vector", "symbols", "logs")
EXPLICIT_ONLY = ("history", "memory", "model")
VALID_TARGETS = STORE_NAMES + ("all",)

_MODEL_DIR_NAME = "models--sentence-transformers--all-MiniLM-L6-v2"
_WALK_MAX_ENTRIES = 50_000


@dataclass
class StoreInfo:
    name: str
    path: str
    exists: bool
    size_bytes: int
    detail: str


def _hf_hub_cache() -> Path:
    try:
        from huggingface_hub import constants

        return Path(constants.HF_HUB_CACHE)
    except Exception:
        pass
    env = (os.environ.get("HF_HUB_CACHE") or "").strip()
    if env:
        return Path(env).expanduser()
    hf_home = (os.environ.get("HF_HOME") or "").strip()
    if hf_home:
        return Path(hf_home).expanduser() / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def detect_repo_root(cwd: Optional[str] = None) -> str:
    base = cwd or os.getcwd()
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=base,
            capture_output=True,
            text=True,
            timeout=10,
        )
        top = (proc.stdout or "").strip()
        if proc.returncode == 0 and top:
            return top
    except (OSError, subprocess.SubprocessError):
        pass
    return base


def _repo_dirs(repo_root: _PathLike, all_repos: bool) -> List[Path]:
    if not all_repos:
        return [repo_state_dir(repo_root)]
    base = state_dir() / "repos"
    try:
        return sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []


def _store_paths(name: str, repo_root: _PathLike, all_repos: bool = False) -> List[Path]:
    if name == "vector":
        return [d / "vector_db" for d in _repo_dirs(repo_root, all_repos)]
    if name == "symbols":
        return [d / "ctags_index.json" for d in _repo_dirs(repo_root, all_repos)]
    if name == "logs":
        return [Path(repo_root) / ".clogem" / "logs"]
    if name == "history":
        return [state_dir() / "session-history.jsonl"]
    if name == "memory":
        return [state_dir() / "memory.json"]
    if name == "model":
        return [_hf_hub_cache() / _MODEL_DIR_NAME]
    return []


def _managed_roots(repo_root: _PathLike) -> List[Path]:
    return [
        state_dir(),
        Path(repo_root) / ".clogem",
        _hf_hub_cache() / _MODEL_DIR_NAME,
    ]


def _is_within(path: _PathLike, roots: Iterable[_PathLike]) -> bool:
    real = os.path.realpath(os.fspath(path))
    for root in roots:
        r = os.path.realpath(os.fspath(root))
        try:
            if os.path.commonpath([real, r]) == r:
                return True
        except ValueError:
            continue
    return False


def _via_symlinked_clogem(name: str, repo_root: _PathLike) -> bool:
    return name == "logs" and os.path.islink(os.path.join(os.fspath(repo_root), ".clogem"))


def _walk_size(path: Path) -> Tuple[int, float]:
    """Total bytes and newest mtime under path, without following symlinks, bounded."""
    total = 0
    newest = 0.0
    seen = 0
    stack = [os.fspath(path)]
    while stack and seen < _WALK_MAX_ENTRIES:
        cur = stack.pop()
        try:
            st = os.lstat(cur)
        except OSError:
            continue
        seen += 1
        newest = max(newest, st.st_mtime)
        import stat as _stat

        if _stat.S_ISDIR(st.st_mode):
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        stack.append(entry.path)
            except OSError:
                continue
        else:
            total += st.st_size
    return total, newest


def _age(mtime: float) -> str:
    if not mtime:
        return ""
    secs = max(0, int(time.time() - mtime))
    if secs < 60:
        return "updated just now"
    if secs < 3600:
        return f"updated {secs // 60}m ago"
    if secs < 86400:
        return f"updated {secs // 3600}h ago"
    return f"updated {secs // 86400}d ago"


def _count_records(path: Path) -> int:
    n = 0
    try:
        with open(path, "rb") as f:
            for line in f:
                if line.strip():
                    n += 1
    except OSError:
        return 0
    return n


def cache_status(repo_root: _PathLike) -> List[StoreInfo]:
    out: List[StoreInfo] = []
    for name in STORE_NAMES:
        path = _store_paths(name, repo_root)[0]
        exists = os.path.lexists(path)
        size = 0
        newest = 0.0
        linked = _via_symlinked_clogem(name, repo_root)
        if exists and not linked:
            size, newest = _walk_size(path)
        if not exists:
            detail = ""
        elif linked:
            detail = "symlink"
        elif name == "history":
            n = _count_records(path)
            detail = f"{n} record{'s' if n != 1 else ''}"
        else:
            detail = _age(newest)
        out.append(StoreInfo(name, str(path), exists, size, detail))
    return out


def format_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def format_status(infos: Sequence[StoreInfo]) -> List[str]:
    rows = [
        (
            i.name,
            format_size(i.size_bytes) if i.exists else "-",
            i.path,
            i.detail if i.exists else "not present",
        )
        for i in infos
    ]
    header = ("store", "size", "path", "detail")
    widths = [max(len(r[c]) for r in rows + [header]) for c in range(3)]
    lines = []
    for r in [header] + rows:
        lines.append(
            "  ".join(r[c].ljust(widths[c]) for c in range(3)) + "  " + r[3]
        )
    return lines


def _delete_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _delete_contents(path: Path) -> None:
    for child in path.iterdir():
        _delete_path(child)


def cache_clear(
    targets: Sequence[str],
    repo_root: _PathLike,
    *,
    assume_yes: bool,
    input_fn: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    all_repos: bool = False,
    interactive: Optional[bool] = None,
) -> int:
    unknown = [t for t in targets if t not in VALID_TARGETS]
    if unknown or not targets:
        say(
            f"Unknown cache target: {', '.join(unknown) or '(none)'}. "
            f"Valid targets: {', '.join(VALID_TARGETS)}."
        )
        return 2

    names: List[str] = []
    for t in targets:
        for n in (ALL_TARGETS if t == "all" else (t,)):
            if n not in names:
                names.append(n)

    if not assume_yes:
        if interactive is None:
            try:
                interactive = sys.stdin.isatty()
            except (AttributeError, ValueError):
                interactive = False
        if not interactive:
            say("Refusing to clear caches without a terminal. Re-run with --yes to confirm.")
            return 2
        permanent = [n for n in names if n in EXPLICIT_ONLY]
        msg = f"Clear: {', '.join(names)}."
        if permanent:
            msg += (
                f" {', '.join(permanent)} cannot be recovered once deleted."
            )
        say(msg)
        try:
            answer = input_fn("Proceed? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if str(answer).strip().lower() not in ("y", "yes"):
            say("Cancelled. Nothing was deleted.")
            return 0

    roots = _managed_roots(repo_root)
    failed = False
    for name in names:
        for path in _store_paths(name, repo_root, all_repos):
            if not os.path.lexists(path):
                say(f"{name}: nothing to clear ({path})")
                continue
            try:
                if name == "logs" and (
                    _via_symlinked_clogem(name, repo_root)
                    or os.path.realpath(path)
                    != os.path.join(os.path.realpath(os.fspath(repo_root)), ".clogem", "logs")
                    and not path.is_symlink()
                ):
                    say(f"{name}: refusing to clear {path}: .clogem is a symlink.")
                    failed = True
                    continue
                if not _is_within(path, roots):
                    say(f"{name}: refusing to delete {path}: it resolves outside Clogem's data folders.")
                    failed = True
                    continue
                if name == "logs" and not path.is_symlink():
                    _delete_contents(path)
                elif name == "logs":
                    say(f"{name}: refusing to follow symlinked logs folder {path}.")
                    failed = True
                    continue
                else:
                    _delete_path(path)
                say(f"{name}: cleared {path}")
            except OSError as e:
                say(f"{name}: could not clear {path}: {e}")
                failed = True
    return 1 if failed else 0


def run_cache(
    action: str,
    targets: Sequence[str] = (),
    *,
    assume_yes: bool = False,
    all_repos: bool = False,
    cwd: Optional[str] = None,
) -> int:
    repo_root = detect_repo_root(cwd)
    if action == "status":
        for line in format_status(cache_status(repo_root)):
            print(line)
        return 0
    if action == "clear":
        return cache_clear(
            list(targets),
            repo_root,
            assume_yes=assume_yes,
            input_fn=input,
            say=print,
            all_repos=all_repos,
        )
    print("Usage: clogem cache status | clear TARGET...")
    return 2
