from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from clogem.core.filelock import FileLock
from clogem.core.redact import redact_text


_DEFAULT_JOURNAL_PATH = ".clogem/session-history.jsonl"
_MAX_TASK_PREVIEW_LEN = 120
_MAX_TASK_REDACT_INPUT = 2000
_LOCK_TIMEOUT = 10
_MAX_TASKS_PER_SESSION = 50
_DEFAULT_MAX_DAYS = 90
_DEFAULT_MAX_BYTES = 5 * 1024 * 1024
_READ_TAIL_BYTES = 1024 * 1024


def _env_positive_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class TurnRecord:
    task_preview: str
    files_written: List[str] = field(default_factory=list)
    success: bool = True


@dataclass
class SessionRecord:
    session_id: str
    started_at: float
    ended_at: float = 0.0
    turns: List[TurnRecord] = field(default_factory=list)
    memory_notes: str = ""

    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "turns": [asdict(t) for t in self.turns],
            "memory_notes": self.memory_notes,
        }

    @classmethod
    def from_dict(cls, d: Dict) -> "SessionRecord":
        turns = [
            TurnRecord(
                task_preview=str(t.get("task_preview", "")),
                files_written=list(t.get("files_written") or []),
                success=bool(t.get("success", True)),
            )
            for t in (d.get("turns") or [])
        ]
        return cls(
            session_id=str(d.get("session_id", "")),
            started_at=float(d.get("started_at", 0)),
            ended_at=float(d.get("ended_at", 0)),
            turns=turns,
            memory_notes=str(d.get("memory_notes", "")),
        )

    def task_summary(self, max_tasks: int = 3) -> str:
        """One-line preview of what was worked on."""
        previews = [t.task_preview for t in self.turns if t.task_preview.strip()]
        if not previews:
            return "(no tasks recorded)"
        shown = previews[:max_tasks]
        suffix = f" … +{len(previews) - max_tasks} more" if len(previews) > max_tasks else ""
        return "; ".join(shown) + suffix

    def all_files_written(self) -> List[str]:
        seen = set()
        out = []
        for t in self.turns:
            for f in t.files_written:
                if f and f not in seen:
                    seen.add(f)
                    out.append(f)
        return out

    def success_rate(self) -> str:
        if not self.turns:
            return "0 turns"
        ok = sum(1 for t in self.turns if t.success)
        n = len(self.turns)
        return f"{n} turn{'s' if n != 1 else ''}, {ok}/{n} ok"


class SessionJournal:
    """
    Append-only log of past clogem sessions.

    One JSON record per line in .clogem/session-history.jsonl.
    The current session is accumulated in memory and flushed on close().
    """

    def __init__(
        self,
        repo_root: str,
        journal_path: Optional[str] = None,
        path: Optional[str] = None,
    ) -> None:
        self.repo_root = os.path.abspath(repo_root)
        if path:
            self._path = os.path.abspath(path)
        else:
            self._path = os.path.join(
                self.repo_root,
                journal_path or _DEFAULT_JOURNAL_PATH,
            )
        self._current: Optional[SessionRecord] = None

    # ------------------------------------------------------------------
    # Write side
    # ------------------------------------------------------------------

    def begin_session(self) -> str:
        session_id = str(uuid.uuid4())[:16]
        self._current = SessionRecord(
            session_id=session_id,
            started_at=time.time(),
        )
        return session_id

    def record_turn(
        self,
        task_preview: str,
        *,
        files_written: Optional[List[str]] = None,
        success: bool = True,
    ) -> None:
        if self._current is None:
            return
        if len(self._current.turns) >= _MAX_TASKS_PER_SESSION:
            return
        preview = redact_text((task_preview or "")[:_MAX_TASK_REDACT_INPUT]).strip()[:_MAX_TASK_PREVIEW_LEN]
        if not preview:
            return
        self._current.turns.append(
            TurnRecord(
                task_preview=preview,
                files_written=list(files_written or []),
                success=success,
            )
        )

    def close(self, memory_notes: str = "") -> None:
        """Finalise the current session and append it to the journal."""
        if self._current is None:
            return
        if not self._current.turns:
            self._current = None
            return
        self._current.ended_at = time.time()
        self._current.memory_notes = redact_text(memory_notes or "").strip()[:2000]
        record, self._current = self._current, None
        # One critical section for append + prune so a concurrent session's
        # record is never lost to prune's read-then-replace. If the lock cannot
        # be acquired, still append (never lose the record) but skip pruning.
        try:
            with FileLock(self._path + ".lock", timeout=_LOCK_TIMEOUT):
                self._flush(record)
                self.prune()
        except (TimeoutError, OSError):
            self._flush(record)

    def _flush(self, record: SessionRecord) -> None:
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        line = json.dumps(record.to_dict(), ensure_ascii=False)
        try:
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def prune(self) -> None:
        """Drop records past the age limit, then oldest records past the size limit."""
        try:
            max_days = _env_positive_int("CLOGEM_JOURNAL_MAX_DAYS", _DEFAULT_MAX_DAYS)
            max_bytes = _env_positive_int("CLOGEM_JOURNAL_MAX_BYTES", _DEFAULT_MAX_BYTES)
            if not os.path.isfile(self._path):
                return
            cutoff = time.time() - max_days * 86400
            kept: List[bytes] = []
            with open(self._path, "rb") as f:
                for raw in f:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        d = json.loads(raw.decode("utf-8"))
                        stamp = float(d.get("ended_at") or d.get("started_at") or 0)
                    except Exception:
                        continue
                    if stamp and stamp < cutoff:
                        continue
                    kept.append(raw)
            total = sum(len(r) + 1 for r in kept)
            drop = 0
            while total > max_bytes and drop < len(kept):
                total -= len(kept[drop]) + 1
                drop += 1
            kept = kept[drop:]
            payload = b"".join(r + b"\n" for r in kept)
            with open(self._path, "rb") as f:
                if f.read() == payload:
                    return
            directory = os.path.dirname(self._path)
            fd, tmp = tempfile.mkstemp(dir=directory, prefix=".journal-", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(payload)
                    out.flush()
                    os.fsync(out.fileno())
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
                os.replace(tmp, self._path)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        except Exception:
            return

    # ------------------------------------------------------------------
    # Read side
    # ------------------------------------------------------------------

    def load_recent(self, n: int = 10) -> List[SessionRecord]:
        """Return the last *n* completed sessions, most recent first."""
        if not os.path.isfile(self._path):
            return []
        records: List[SessionRecord] = []
        try:
            with open(self._path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                offset = max(0, size - _READ_TAIL_BYTES)
                f.seek(offset)
                data = f.read()
            if offset > 0:
                nl = data.find(b"\n")
                data = b"" if nl < 0 else data[nl + 1 :]
            for raw in data.split(b"\n"):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    d = json.loads(raw.decode("utf-8"))
                    records.append(SessionRecord.from_dict(d))
                except Exception:
                    continue
        except OSError:
            return []
        return list(reversed(records))[:n]

    # ------------------------------------------------------------------
    # Context formatting — injected into the LLM prompt on resume
    # ------------------------------------------------------------------

    @staticmethod
    def format_resume_context(record: SessionRecord) -> str:
        """
        Build a context block describing a past session, injected into
        the current session's memory/prompt so the LLM knows what was done.
        """
        import datetime

        when = ""
        if record.started_at:
            dt = datetime.datetime.fromtimestamp(record.started_at)
            when = dt.strftime("%Y-%m-%d %H:%M")

        lines = [
            f"## Resumed session — {when}",
            f"Session ID: {record.session_id}",
            f"Stats: {record.success_rate()}",
            "",
        ]

        previews = [t.task_preview for t in record.turns if t.task_preview.strip()]
        if previews:
            lines.append("### Tasks worked on")
            for p in previews:
                lines.append(f"  - {p}")
            lines.append("")

        files = record.all_files_written()
        if files:
            lines.append("### Files written")
            for f in files[:20]:
                lines.append(f"  - {f}")
            if len(files) > 20:
                lines.append(f"  … and {len(files) - 20} more")
            lines.append("")

        if record.memory_notes:
            lines.append("### Memory at session end")
            lines.append(record.memory_notes)
            lines.append("")

        lines.append(
            "Continue from where this session left off. "
            "The files listed above are already in the repo unless deleted."
        )

        return "\n".join(lines)
