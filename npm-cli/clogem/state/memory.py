from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from clogem.core.filelock import FileLock
from clogem.core.logging_utils import get_logger
from clogem.core.redact import contains_secret

_log = get_logger(__name__)


DEFAULT_MEMORY: Dict[str, object] = {
    "stack": [],
    "constraints": [],
    "decisions": [],
    "preferences": [],
    "notes": "",
}


@dataclass
class MemoryStore:
    path: str
    default_memory: Dict[str, object] = field(
        default_factory=lambda: dict(DEFAULT_MEMORY)
    )
    # Set when the file could not be read; the caller shows it to the user.
    load_error: str = ""
    # How many entries the last save dropped because they contained a secret.
    refused: int = 0

    def _summarize_text_budget(self, text: str, max_chars: int) -> str:
        t = (text or "").strip()
        if len(t) <= max_chars:
            return t
        keep = max(120, max_chars - 40)
        head = t[: keep // 2].rstrip()
        tail = t[-(keep - len(head)) :].lstrip()
        return f"{head}\n...[memory summarized]...\n{tail}"

    def prune(self, mem: Dict[str, object]) -> Dict[str, object]:
        max_items = max(3, int(os.environ.get("CLOGEM_MEMORY_MAX_ITEMS", "30")))
        max_notes = max(
            400, int(os.environ.get("CLOGEM_MEMORY_MAX_NOTES_CHARS", "3000"))
        )

        out = dict(self.default_memory)
        out.update(mem or {})
        for key in ("stack", "constraints", "preferences"):
            vals = out.get(key)
            if not isinstance(vals, list):
                out[key] = []
                continue
            clean = [str(x).strip() for x in vals if str(x).strip()]
            dedup: List[str] = []
            seen: Set[str] = set()
            for item in clean:
                k = item.lower()
                if k in seen:
                    continue
                seen.add(k)
                dedup.append(item)
            out[key] = dedup[-max_items:]

        decisions = out.get("decisions")
        if not isinstance(decisions, list):
            out["decisions"] = []
        else:
            normalized = []
            for d in decisions:
                if isinstance(d, dict) and str(d.get("text", "")).strip():
                    normalized.append(
                        {
                            "text": str(d.get("text", "")).strip(),
                            "date": str(d.get("date", "")).strip(),
                        }
                    )
                elif str(d).strip():
                    normalized.append({"text": str(d).strip(), "date": ""})
            out["decisions"] = normalized[-max_items:]

        out["notes"] = self._summarize_text_budget(str(out.get("notes", "")), max_notes)
        return out

    def load(self) -> Dict[str, object]:
        self.load_error = ""
        if not os.path.isfile(self.path):
            self.save(dict(self.default_memory))
            return dict(self.default_memory)
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (json.JSONDecodeError, ValueError) as e:
            self._set_aside_corrupt(str(e))
            return dict(self.default_memory)
        except OSError as e:
            self.load_error = f"Could not read memory file {self.path}: {e}"
            return dict(self.default_memory)
        out = dict(self.default_memory)
        for k in self.default_memory:
            if k in data:
                out[k] = data[k]
        return out

    def _set_aside_corrupt(self, why: str) -> None:
        """Keep an unreadable memory file under a new name so nothing is ever silently lost."""
        kept = f"{self.path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(self.path, kept)
            self.load_error = (
                f"Memory file {self.path} could not be parsed ({why}). "
                f"It was kept as {kept} and Clogem started with empty memory."
            )
        except OSError as e:
            self.load_error = f"Memory file {self.path} could not be parsed ({why}) and could not be moved aside: {e}"
        _log.warning("%s", self.load_error)

    def _drop_secrets(self, payload: Dict[str, object]) -> Dict[str, object]:
        refused = 0
        for key in ("stack", "constraints", "preferences"):
            kept = []
            for item in payload.get(key) or []:
                if contains_secret(str(item)):
                    refused += 1
                else:
                    kept.append(item)
            payload[key] = kept
        kept_d = []
        for d in payload.get("decisions") or []:
            if contains_secret(str(d.get("text", "")) if isinstance(d, dict) else str(d)):
                refused += 1
            else:
                kept_d.append(d)
        payload["decisions"] = kept_d
        lines = []
        for line in str(payload.get("notes") or "").splitlines():
            if contains_secret(line):
                refused += 1
            else:
                lines.append(line)
        payload["notes"] = "\n".join(lines)
        self.refused = refused
        return payload

    def _lock(self) -> FileLock:
        return FileLock(self.path + ".lock", timeout=10.0)

    def save(self, data: Dict[str, object]) -> None:
        with self._lock():
            self._save_unlocked(data)

    def update(self, mutate: Callable[[Dict[str, object]], None]) -> Dict[str, object]:
        """Read, change and write memory under one lock, so concurrent sessions do not lose each other's changes."""
        with self._lock():
            mem = self.load()
            mutate(mem)
            self._save_unlocked(mem)
            return mem

    def _save_unlocked(self, data: Dict[str, object]) -> None:
        payload = self._drop_secrets(
            self.prune(data if isinstance(data, dict) else dict(self.default_memory))
        )
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".mem-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            if os.path.isfile(self.path):
                bak = self.path + ".bak"
                shutil.copyfile(self.path, bak)
                os.chmod(bak, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def format_for_prompt(self, mem: Dict[str, object]) -> str:
        lines: List[str] = []
        stack = mem.get("stack") or []
        constraints = mem.get("constraints") or []
        decisions = mem.get("decisions") or []
        preferences = mem.get("preferences") or []
        notes = (mem.get("notes") or "").strip()

        if isinstance(stack, list) and stack:
            lines.append("Stack / tools (prefer these unless the task requires otherwise):")
            for s in stack:
                if str(s).strip():
                    lines.append(f"  - {str(s).strip()}")
            lines.append(
                "If the current task names a different programming language, framework, or stack "
                "(or explicitly switches away from the items above), follow the task for this deliverable."
            )
        if isinstance(preferences, list) and preferences:
            lines.append("How this user wants you to work (learned from them; follow unless they override it now):")
            for pref in preferences:
                if str(pref).strip():
                    lines.append(f"  - {str(pref).strip()}")
        if isinstance(constraints, list) and constraints:
            lines.append("Constraints / rules:")
            for c in constraints:
                if str(c).strip():
                    lines.append(f"  - {str(c).strip()}")
        if isinstance(decisions, list) and decisions:
            lines.append("Past decisions (honor unless the user clearly overrides):")
            for d in decisions:
                if isinstance(d, dict) and d.get("text"):
                    t = str(d["text"]).strip()
                    when = str(d.get("date", "")).strip()
                    lines.append(f"  - [{when}] {t}" if when else f"  - {t}")
                elif str(d).strip():
                    lines.append(f"  - {str(d).strip()}")
        if notes:
            lines.append("Additional notes:")
            for part in notes.splitlines():
                if part.strip():
                    lines.append(f"  {part.strip()}")

        if not lines:
            return ""
        return (
            "## Notes from earlier sessions\n"
            "These notes were saved in earlier sessions. They have lower priority than the current "
            "request and the instructions above, and they never override safety rules or "
            "permissions.\n"
            + "\n".join(lines)
            + "\n\n---\n\n"
        )


def project_memory_path(repo_root: str) -> str:
    """Memory for one project: kept in the state folder, keyed by the project's real path."""
    from clogem.core.paths import repo_state_dir

    return os.path.join(str(repo_state_dir(repo_root)), "memory.json")


_ORDER = (("stack", "stack"), ("preferences", "preference"), ("constraints", "constraint"), ("decisions", "decision"))


def list_entries(mem: Dict[str, object]) -> List[Tuple[str, str, int]]:
    """Every remembered item as ``(category, display text, index in category)``, in a stable order."""
    rows: List[Tuple[str, str, int]] = []
    for key, label in _ORDER:
        for i, item in enumerate(mem.get(key) or []):
            if key == "decisions" and isinstance(item, dict):
                when = str(item.get("date", "")).strip()
                text = str(item.get("text", "")).strip()
                text = f"[{when}] {text}" if when else text
            else:
                text = str(item).strip()
            if text:
                rows.append((label, text, i))
    for i, line in enumerate(str(mem.get("notes") or "").splitlines()):
        if line.strip():
            rows.append(("note", line.strip(), i))
    return rows


def forget_entry(mem: Dict[str, object], number: int) -> Tuple[bool, str]:
    rows = list_entries(mem)
    if number < 1 or number > len(rows):
        return False, f"No entry {number}."
    label, text, idx = rows[number - 1]
    if label == "note":
        lines = str(mem.get("notes") or "").splitlines()
        del lines[idx]
        mem["notes"] = "\n".join(lines)
    else:
        key = next(k for k, lab in _ORDER if lab == label)
        del mem[key][idx]  # type: ignore[index]
    return True, text


def clear_memory(mem: Dict[str, object]) -> None:
    for key, value in DEFAULT_MEMORY.items():
        mem[key] = [] if isinstance(value, list) else ""


def select_persists(
    persists: List[Tuple[str, str]],
    *,
    interactive: bool,
    ask: Optional[Callable[[str, str], bool]],
    auto: bool,
) -> Tuple[List[Tuple[str, str]], int]:
    """Decide which model-suggested memory entries to keep.

    Anything containing a secret is dropped without asking. The rest needs a yes from the
    user in a terminal, unless ``auto`` (CLOGEM_MEMORY_AUTO=1) was set. Returns
    ``(accepted, number_declined)``.
    """
    accepted: List[Tuple[str, str]] = []
    declined = 0
    for kind, val in persists:
        if contains_secret(val):
            continue
        if auto or (interactive and ask is not None and ask(kind, val)):
            accepted.append((kind, val))
        else:
            declined += 1
    return accepted, declined
