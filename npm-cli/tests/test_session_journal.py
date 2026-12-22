from __future__ import annotations

import json
import os
import time

import pytest

from clogem.state.session_journal import SessionJournal, SessionRecord, TurnRecord


# ---------------------------------------------------------------------------
# SessionRecord helpers
# ---------------------------------------------------------------------------

def _make_record(**kwargs) -> SessionRecord:
    defaults = dict(
        session_id="abc123",
        started_at=1_700_000_000.0,
        ended_at=1_700_000_060.0,
        turns=[],
        memory_notes="",
    )
    defaults.update(kwargs)
    return SessionRecord(**defaults)


def test_task_summary_empty():
    rec = _make_record()
    assert rec.task_summary() == "(no tasks recorded)"


def test_task_summary_shows_previews():
    rec = _make_record(
        turns=[
            TurnRecord(task_preview="build a REST API"),
            TurnRecord(task_preview="add tests"),
            TurnRecord(task_preview="write docs"),
            TurnRecord(task_preview="fix CI"),
        ]
    )
    summary = rec.task_summary(max_tasks=2)
    assert "build a REST API" in summary
    assert "add tests" in summary
    assert "+2 more" in summary


def test_all_files_written_deduplicates():
    rec = _make_record(
        turns=[
            TurnRecord(task_preview="t1", files_written=["a.py", "b.py"]),
            TurnRecord(task_preview="t2", files_written=["b.py", "c.py"]),
        ]
    )
    files = rec.all_files_written()
    assert files == ["a.py", "b.py", "c.py"]


def test_success_rate_all_ok():
    rec = _make_record(
        turns=[
            TurnRecord(task_preview="t1", success=True),
            TurnRecord(task_preview="t2", success=True),
        ]
    )
    assert "2/2 ok" in rec.success_rate()


def test_success_rate_partial():
    rec = _make_record(
        turns=[
            TurnRecord(task_preview="t1", success=True),
            TurnRecord(task_preview="t2", success=False),
        ]
    )
    assert "1/2 ok" in rec.success_rate()


def test_from_dict_roundtrip():
    original = _make_record(
        turns=[
            TurnRecord(task_preview="build thing", files_written=["x.py"], success=True),
        ],
        memory_notes="stack: Python",
    )
    restored = SessionRecord.from_dict(original.to_dict())
    assert restored.session_id == original.session_id
    assert len(restored.turns) == 1
    assert restored.turns[0].task_preview == "build thing"
    assert restored.turns[0].files_written == ["x.py"]
    assert restored.memory_notes == "stack: Python"


# ---------------------------------------------------------------------------
# SessionJournal write / read
# ---------------------------------------------------------------------------

def test_journal_write_and_read_recent(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    journal.record_turn("build an API", files_written=["api.py"], success=True)
    journal.record_turn("write tests", files_written=["test_api.py"], success=True)
    journal.close(memory_notes="stack: Python, FastAPI")

    recent = journal.load_recent(n=5)
    assert len(recent) == 1
    rec = recent[0]
    assert len(rec.turns) == 2
    assert rec.turns[0].task_preview == "build an API"
    assert rec.turns[0].files_written == ["api.py"]
    assert "Python" in rec.memory_notes


def test_journal_skips_empty_sessions(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    # No turns recorded
    journal.close()

    assert journal.load_recent() == []


def test_journal_multiple_sessions(tmp_path):
    journal = SessionJournal(str(tmp_path))

    for i in range(3):
        journal.begin_session()
        journal.record_turn(f"task {i}")
        journal.close()

    recent = journal.load_recent(n=5)
    assert len(recent) == 3
    # Most recent first
    assert recent[0].turns[0].task_preview == "task 2"
    assert recent[1].turns[0].task_preview == "task 1"
    assert recent[2].turns[0].task_preview == "task 0"


def test_journal_load_recent_caps_at_n(tmp_path):
    journal = SessionJournal(str(tmp_path))
    for i in range(10):
        journal.begin_session()
        journal.record_turn(f"task {i}")
        journal.close()

    recent = journal.load_recent(n=3)
    assert len(recent) == 3


def test_journal_no_file_returns_empty(tmp_path):
    journal = SessionJournal(str(tmp_path))
    assert journal.load_recent() == []


def test_journal_truncates_long_preview(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    long_task = "x" * 200
    journal.record_turn(long_task)
    journal.close()

    recent = journal.load_recent()
    assert len(recent[0].turns[0].task_preview) <= 120


def test_journal_caps_turns_per_session(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    for i in range(60):
        journal.record_turn(f"task {i}")
    journal.close()

    recent = journal.load_recent()
    assert len(recent[0].turns) == 50  # _MAX_TASKS_PER_SESSION


def test_journal_survives_corrupt_lines(tmp_path):
    path = tmp_path / ".clogem" / "session-history.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        '{"session_id":"ok","started_at":1.0,"ended_at":2.0,"turns":[{"task_preview":"t","files_written":[],"success":true}],"memory_notes":""}\n'
        "NOT VALID JSON\n",
        encoding="utf-8",
    )
    journal = SessionJournal(str(tmp_path))
    recent = journal.load_recent()
    assert len(recent) == 1
    assert recent[0].session_id == "ok"


# ---------------------------------------------------------------------------
# format_resume_context
# ---------------------------------------------------------------------------

def test_format_resume_context_contains_key_sections():
    rec = SessionRecord(
        session_id="test-id",
        started_at=1_700_000_000.0,
        ended_at=1_700_000_060.0,
        turns=[
            TurnRecord(task_preview="build REST API", files_written=["api.py"], success=True),
            TurnRecord(task_preview="write tests", files_written=["test_api.py"], success=True),
        ],
        memory_notes="stack: Python, FastAPI",
    )
    ctx = SessionJournal.format_resume_context(rec)
    assert "Resumed session" in ctx
    assert "build REST API" in ctx
    assert "write tests" in ctx
    assert "api.py" in ctx
    assert "test_api.py" in ctx
    assert "Python, FastAPI" in ctx
    assert "Continue from where this session left off" in ctx


def test_format_resume_context_no_files():
    rec = SessionRecord(
        session_id="x",
        started_at=1_700_000_000.0,
        ended_at=1_700_000_060.0,
        turns=[TurnRecord(task_preview="just talked", files_written=[], success=True)],
        memory_notes="",
    )
    ctx = SessionJournal.format_resume_context(rec)
    assert "just talked" in ctx
    assert "Files written" not in ctx


# ---------------------------------------------------------------------------
# Explicit path + redaction
# ---------------------------------------------------------------------------

def test_journal_explicit_absolute_path(tmp_path):
    target = tmp_path / "state" / "session-history.jsonl"
    journal = SessionJournal(str(tmp_path / "repo"), path=str(target))
    journal.begin_session()
    journal.record_turn("hello")
    journal.close()
    assert target.is_file()
    assert not (tmp_path / "repo").exists()
    assert journal.load_recent()[0].turns[0].task_preview == "hello"


def test_journal_redacts_task_text(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    journal.record_turn("deploy with sk-abcdefghijklmnopqrstuvwxyz123456 now")
    journal.close()
    raw = (tmp_path / ".clogem" / "session-history.jsonl").read_text(encoding="utf-8")
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in raw
    assert "[REDACTED:openai]" in raw


# ---------------------------------------------------------------------------
# Retention and bounded reads
# ---------------------------------------------------------------------------

def _line(session_id: str, started: float, preview: str = "task") -> str:
    rec = SessionRecord(
        session_id=session_id,
        started_at=started,
        ended_at=started + 1,
        turns=[TurnRecord(task_preview=preview)],
    )
    return json.dumps(rec.to_dict()) + "\n"


def test_close_prunes_records_older_than_max_days(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_JOURNAL_MAX_DAYS", "10")
    path = tmp_path / "h.jsonl"
    old = time.time() - 30 * 86400
    path.write_text(_line("old", old) + _line("recent", time.time() - 86400), encoding="utf-8")
    j = SessionJournal(str(tmp_path), path=str(path))
    j.begin_session()
    j.record_turn("new work")
    j.close()
    ids = [json.loads(x)["session_id"] for x in path.read_text().splitlines()]
    assert "old" not in ids and "recent" in ids and len(ids) == 2


def test_close_prunes_to_max_bytes_dropping_oldest(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_JOURNAL_MAX_BYTES", "1500")
    path = tmp_path / "h.jsonl"
    now = time.time()
    path.write_text(
        "".join(_line(f"s{i}", now - 1000 + i, "x" * 100) for i in range(30)),
        encoding="utf-8",
    )
    j = SessionJournal(str(tmp_path), path=str(path))
    j.begin_session()
    j.record_turn("latest")
    j.close()
    assert path.stat().st_size <= 1500
    ids = [json.loads(x)["session_id"] for x in path.read_text().splitlines()]
    assert "s0" not in ids and "s29" in ids
    assert len(ids) >= 2
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600


def test_invalid_retention_env_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_JOURNAL_MAX_DAYS", "abc")
    monkeypatch.setenv("CLOGEM_JOURNAL_MAX_BYTES", "-5")
    path = tmp_path / "h.jsonl"
    path.write_text(_line("keep", time.time() - 5 * 86400), encoding="utf-8")
    j = SessionJournal(str(tmp_path), path=str(path))
    j.begin_session()
    j.record_turn("t")
    j.close()
    assert "keep" in path.read_text()


def test_prune_never_raises(tmp_path, monkeypatch):
    path = tmp_path / "h.jsonl"
    path.write_text(_line("a", 1.0), encoding="utf-8")
    j = SessionJournal(str(tmp_path), path=str(path))
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    j.prune()


def test_load_recent_reads_only_the_tail(tmp_path):
    path = tmp_path / "h.jsonl"
    now = time.time()
    lines = [_line(f"s{i}", now - 5000 + i, "p" * 200) for i in range(6000)]
    path.write_text("".join(lines), encoding="utf-8")
    assert path.stat().st_size > 1024 * 1024
    j = SessionJournal(str(tmp_path), path=str(path))
    recs = j.load_recent(n=3)
    assert [r.session_id for r in recs] == ["s5999", "s5998", "s5997"]
    all_recs = j.load_recent(n=100000)
    assert len(all_recs) < 6000


def test_load_recent_tolerates_malformed_lines(tmp_path):
    path = tmp_path / "h.jsonl"
    path.write_text("garbage\n" + _line("ok", 5.0) + "{not json\n[1,2]\n", encoding="utf-8")
    recs = SessionJournal(str(tmp_path), path=str(path)).load_recent()
    assert [r.session_id for r in recs] == ["ok"]


def test_journal_redacts_memory_notes(tmp_path):
    journal = SessionJournal(str(tmp_path))
    journal.begin_session()
    journal.record_turn("task", success=True)
    journal.close(memory_notes="key sk-abcdefghijklmnopqrstuvwxyz123456 here")
    rec = journal.load_recent(n=1)[0]
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in rec.memory_notes
    assert "[REDACTED" in rec.memory_notes


def test_record_turn_caps_text_before_redacting(tmp_path):
    import time

    j = SessionJournal(str(tmp_path))
    j.begin_session()
    start = time.perf_counter()
    j.record_turn("a-" * 500000)
    assert time.perf_counter() - start < 2.0
    assert len(j._current.turns[0].task_preview) <= 120


def _close_session(path, tag, n=5):
    j = SessionJournal(str(os.path.dirname(path)), path=path)
    j.begin_session()
    for i in range(n):
        j.record_turn(f"{tag} turn {i}")
    j.close()


def test_concurrent_close_threads_lose_no_records(tmp_path):
    import threading

    path = str(tmp_path / "j" / "history.jsonl")
    threads = [threading.Thread(target=_close_session, args=(path, f"t{i}")) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    _assert_all_sessions_present(path, 8)


def _assert_all_sessions_present(path, count):
    with open(path, encoding="utf-8") as f:
        recs = [json.loads(line) for line in f if line.strip()]
    ids = [r["session_id"] for r in recs]
    assert len(ids) == len(set(ids)) == count
    assert all(len(r["turns"]) == 5 for r in recs)


def test_concurrent_close_processes_lose_no_records(tmp_path):
    import subprocess
    import sys

    path = str(tmp_path / "j" / "history.jsonl")
    os.makedirs(os.path.dirname(path))
    # seed so prune always has something to read and rewrite
    _close_session(path, "seed")
    code = (
        "import os, sys\n"
        "from clogem.state.session_journal import SessionJournal\n"
        "path, tag = sys.argv[1:3]\n"
        "j = SessionJournal(os.path.dirname(path), path=path)\n"
        "j.begin_session()\n"
        "[j.record_turn(f'{tag} turn {i}') for i in range(5)]\n"
        "j.close()\n"
    )
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=root)
    procs = [
        subprocess.Popen([sys.executable, "-c", code, path, f"p{i}"], env=env, cwd=root)
        for i in range(6)
    ]
    for p in procs:
        assert p.wait(timeout=60) == 0
    _assert_all_sessions_present(path, 7)


def test_close_lock_file_is_private(tmp_path):
    path = str(tmp_path / "history.jsonl")
    _close_session(path, "x")
    assert (os.stat(path + ".lock").st_mode & 0o777) == 0o600


def test_close_appends_even_if_lock_times_out(tmp_path, monkeypatch):
    import clogem.state.session_journal as sj

    class Boom:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            raise TimeoutError("nope")

        def __exit__(self, *a):
            pass

    monkeypatch.setattr(sj, "FileLock", Boom)
    path = str(tmp_path / "history.jsonl")
    _close_session(path, "x")
    _assert_all_sessions_present(path, 1)
