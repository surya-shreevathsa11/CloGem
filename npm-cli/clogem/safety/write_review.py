"""Review and approval decisions for planned model writes (pure; I/O is injected)."""
from __future__ import annotations

import os
import subprocess
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from clogem.safety.write_safety import PlannedWrite, WritePlan

_GIT_TIMEOUT = 5


def approval_mode_from_env(value: Optional[str]) -> str:
    """Map CLOGEM_WRITE_APPROVAL to "session" (default), "always" or "off"."""
    v = (value or "").strip().lower()
    if v in ("1", "true", "yes", "on", "always"):
        return "always"
    if v in ("0", "false", "no", "off", "never"):
        return "off"
    return "session"


def _git(root: str, *args: str) -> Optional[str]:
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def _git_status(repo_root: str, rels: Sequence[str]) -> Optional[Dict[str, str]]:
    """{rel: state} for dirty paths, or None when git/work tree is unavailable."""
    if not rels or not os.path.isdir(repo_root):
        return None
    prefix = _git(repo_root, "rev-parse", "--show-prefix")
    if prefix is None:
        return None
    prefix = prefix.strip()
    out = _git(repo_root, "status", "--porcelain", "-z", "--", *[p for p in rels])
    if out is None:
        return None
    result: Dict[str, str] = {}
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        x, y, path = e[0], e[1], e[3:]
        if x in "RC":
            i += 1  # skip the original-path entry
        if prefix and path.startswith(prefix):
            path = path[len(prefix):]
        if x == "?" and y == "?":
            state = "untracked"
        elif x not in " ?":
            state = "staged"
        elif y == "D":
            state = "deleted"
        else:
            state = "modified"
        result[path] = state
    return result


def git_status_map(repo_root: str, rels: Sequence[str]) -> Dict[str, str]:
    """{rel: "modified"|"untracked"|"staged"|"deleted"} for dirty paths; {} if git is unavailable.

    Never raises. Clean files are absent from the result.
    """
    try:
        return _git_status(repo_root, list(rels)) or {}
    except Exception:
        return {}


def _fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _yes(answer: str, default: bool) -> bool:
    a = (answer or "").strip().lower()
    if not a:
        return default
    return a in ("y", "yes")


def _ask(input_fn: Callable[[str], str], prompt: str, default: bool) -> bool:
    try:
        return _yes(input_fn(prompt), default)
    except (EOFError, KeyboardInterrupt):
        return False


def review_and_decide(
    plan: WritePlan,
    *,
    repo_root: str,
    interactive: bool,
    assume_yes: bool,
    god_mode: bool,
    approval_mode: str,
    session_state: dict,
    input_fn: Callable[[str], str],
    say: Callable[[str], None],
    git_status_fn: Optional[Callable[[str, Sequence[str]], Optional[Dict[str, str]]]] = None,
) -> Tuple[List[PlannedWrite], List[PlannedWrite]]:
    """Print a summary and decide which planned writes may proceed.

    Returns (approved, skipped), each in plan order. Never touches files.
    ``git_status_fn`` may return None (unavailable) or a dict of dirty paths.
    """
    items = list(plan.items)
    if not items:
        return [], []

    existing = [i.rel for i in items if not i.is_new and i.kind != "blocked"]
    status = None
    if existing:
        try:
            status = (git_status_fn or _git_status)(repo_root, existing)
        except Exception:
            status = None

    say("Planned writes:")
    for it in items:
        if it.kind == "blocked":
            note = f"BLOCKED: {it.reason}"
        else:
            parts = ["new" if it.is_new else "modified", _fmt_size(it.size_bytes)]
            if it.kind == "protected":
                parts.append(f"PROTECTED: {it.reason}")
            if not it.is_new:
                parts.append(f"git: {status.get(it.rel, 'clean')}" if status is not None else "git status unavailable")
            note = ", ".join(parts)
        say(f"  {it.rel}  [{note}]")

    approved: List[PlannedWrite] = []
    skipped: List[PlannedWrite] = []
    ordinary: List[PlannedWrite] = []

    for it in items:
        if it.kind == "blocked":
            say(f"Skipped {it.rel}: {it.reason}")
            skipped.append(it)
        elif it.kind == "protected":
            if not interactive:
                say(
                    f"Skipped protected file {it.rel} ({it.reason}): needs interactive approval; "
                    "--yes and god mode do not approve it"
                )
                skipped.append(it)
            elif _ask(input_fn, f"Write PROTECTED file {it.rel} ({it.reason})? [y/N] ", False):
                approved.append(it)
            else:
                say(f"Skipped protected file {it.rel} ({it.reason}): not approved")
                skipped.append(it)
        else:
            ordinary.append(it)

    ok = True
    if ordinary:
        auto = assume_yes or god_mode or not interactive
        if approval_mode == "off":
            ok = True
        elif approval_mode == "always":
            if interactive:
                ok = _ask(input_fn, f"Write {len(ordinary)} file(s)? [Y/n] ", True)
            else:
                ok = assume_yes or god_mode
                if not ok:
                    say(
                        "Skipped "
                        + ", ".join(i.rel for i in ordinary)
                        + ": write approval is required (CLOGEM_WRITE_APPROVAL) and there is no terminal; use --yes"
                    )
        else:
            remembered = session_state.get("ordinary_approved")
            if auto:
                ok = True
            elif remembered is not None:
                ok = bool(remembered)
            else:
                ok = _ask(input_fn, f"Write {len(ordinary)} file(s)? [Y/n] ", True)
                session_state["ordinary_approved"] = ok
            if not ok:
                say("Skipped " + ", ".join(i.rel for i in ordinary) + ": write not approved")
        if ok:
            approved.extend(ordinary)
        else:
            skipped.extend(ordinary)

    order = {id(i): n for n, i in enumerate(items)}
    approved.sort(key=lambda i: order[id(i)])
    skipped.sort(key=lambda i: order[id(i)])
    return approved, skipped
