from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from typing import Any, Awaitable, Callable, Optional, Tuple

from clogem.core.paths import ensure_project_clogem_dir, repo_state_dir

PLAN_FILENAME = "plan.md"
PLAN_DIRNAME = ".clogem"


def plan_path(repo_root: str) -> str:
    """The human-readable copy of the plan. Clogem never reads the plan from here."""
    return os.path.join(repo_root, PLAN_DIRNAME, PLAN_FILENAME)


def plan_record_path(repo_root: str) -> str:
    """Where the approved plan is recorded: Clogem's own state folder, keyed by repository."""
    return os.path.join(str(repo_state_dir(repo_root)), "plan.json")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_record(repo_root: str) -> Optional[dict]:
    try:
        with open(plan_record_path(repo_root), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or not isinstance(rec.get("content"), str):
        return None
    if rec.get("sha256") != _sha(rec["content"]):
        return None  # edited after it was approved
    try:
        float(rec.get("approved_at"))
    except (TypeError, ValueError):
        return None
    return rec


def _read_copy(repo_root: str) -> Optional[str]:
    try:
        with open(plan_path(repo_root), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def plan_status(repo_root: str, ttl_hours: int) -> Tuple[str, str]:
    """``(state, content)``: ok, edited-copy, expired, unapproved-file or none."""
    rec = _load_record(repo_root)
    copy = _read_copy(repo_root)
    if rec is None:
        return ("unapproved-file" if copy else "none"), ""
    age_h = (time.time() - float(rec["approved_at"])) / 3600.0
    if age_h > max(1, ttl_hours):
        return "expired", ""
    if copy is not None and _sha(copy) != rec["sha256"]:
        return "edited-copy", rec["content"]
    return "ok", rec["content"]


def read_plan_block(repo_root: str, ttl_hours: int) -> str:
    """The approved plan for this repository, or "" when there is none.

    Only a plan that ``/plan`` recorded in this install is used. A ``.clogem/plan.md`` that
    arrived with a checkout or a clone has no record and is ignored, however new it is.
    """
    state, content = plan_status(repo_root, ttl_hours)
    if state not in ("ok", "edited-copy") or not content.strip():
        return ""
    return f"## Approved plan (created by /plan in this install)\n\n{content.strip()}\n\n"


def _atomic_private_write(path: str, text: str) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".plan-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_plan_file(repo_root: str, content: str) -> str:
    """Record an approved plan and write a readable copy; returns the copy's path."""
    body = content.strip()
    record = {
        "version": 1,
        "approved_at": time.time(),
        "content": body,
        "sha256": _sha(body),
        "repo": os.path.realpath(repo_root),
    }
    _atomic_private_write(plan_record_path(repo_root), json.dumps(record, indent=2))
    path = plan_path(repo_root)
    ensure_project_clogem_dir(os.path.join(repo_root, PLAN_DIRNAME))
    with open(path, "w", encoding="utf-8") as f:
        f.write(body + "\n")
    return path


def clear_plan_file(repo_root: str) -> bool:
    removed = False
    for path in (plan_record_path(repo_root), plan_path(repo_root)):
        try:
            os.remove(path)
            removed = True
        except OSError:
            pass
    return removed


def wants_plan_slash(task: str) -> bool:
    t = task.strip().lower()
    return t in ("/plan", "/plan show", "/plan clear") or t.startswith("/plan ")


async def run_plan_slash_command(
    task: str,
    repo_root: str,
    *,
    console: Any,
    Text: Callable[..., Any],
    MUTED: str,
    LOG_OK: str,
    section_rule: Callable[[str], None],
    run_role: Callable[[str, str, str], Awaitable[Tuple[str, str, int]]],
    ttl_hours: int,
) -> bool:
    """Handle /plan show|clear|generation. Returns True if handled."""
    t = task.strip()
    low = t.lower()
    if low == "/plan show":
        block = read_plan_block(repo_root, ttl_hours)
        state, _content = plan_status(repo_root, ttl_hours)
        notes = {
            "unapproved-file": "(.clogem/plan.md was not created by /plan in this install, so it is ignored)",
            "expired": "(the last plan has expired; run /plan <task> again)",
            "edited-copy": "(.clogem/plan.md was edited after approval; the approved plan is used, not the edited copy)",
        }
        section_rule("Plan")
        console.print()
        console.print(Text(block or notes.get(state, "(no plan)"), style=MUTED))
        if block and state in notes:
            console.print(Text(notes[state], style=MUTED))
        console.print()
        return True
    if low == "/plan clear":
        clear_plan_file(repo_root)
        console.print(Text("Cleared the plan", style=LOG_OK))
        console.print()
        return True
    if low.startswith("/plan "):
        user_task = t[len("/plan ") :].strip()
    elif low == "/plan":
        console.print(Text("Usage: /plan <task description>", style=MUTED))
        console.print()
        return True
    else:
        return False

    from clogem.providers import prompts as prompt_defs

    prompt = (
        "You are the planner for Clogem. Write a concise implementation plan in markdown.\n"
        "Include: goal, acceptance criteria, target files, risks, out of scope.\n"
        "Do NOT write code fences for full implementations.\n\n"
        f"Task:\n{user_task}\n"
    )
    out, err, rc = await run_role("planner", prompt, "Planner: writing plan...")
    if rc != 0 or not (out or "").strip():
        console.print(Text(f"Plan failed: {err or 'empty'}", style=MUTED))
        console.print()
        return True
    path = write_plan_file(repo_root, out)
    section_rule("Plan saved")
    console.print(Text(f"Wrote: {path}", style=LOG_OK))
    console.print()
    return True
