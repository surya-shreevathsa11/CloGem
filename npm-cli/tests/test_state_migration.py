from __future__ import annotations

from pathlib import Path

from clogem.state.state_migration import migrate_legacy_state


def _legacy(tmp_path: Path):
    legacy = tmp_path / "app"
    (legacy / ".clogem").mkdir(parents=True)
    return legacy, tmp_path / "state"


def test_moves_memory_and_journal(tmp_path: Path):
    legacy, state = _legacy(tmp_path)
    (legacy / "memory.json").write_text('{"a": 1}', encoding="utf-8")
    (legacy / ".clogem" / "session-history.jsonl").write_text("line\n", encoding="utf-8")
    done = migrate_legacy_state(legacy, state)
    assert sorted(done) == ["memory.json", "session-history.jsonl"]
    assert (state / "memory.json").read_text(encoding="utf-8") == '{"a": 1}'
    assert (state / "session-history.jsonl").read_text(encoding="utf-8") == "line\n"
    assert not (legacy / "memory.json").exists()
    assert (legacy / "memory.json.migrated").is_file()
    assert (legacy / ".clogem" / "session-history.jsonl.migrated").is_file()


def test_repeat_run_is_noop(tmp_path: Path):
    legacy, state = _legacy(tmp_path)
    (legacy / "memory.json").write_text("{}", encoding="utf-8")
    assert migrate_legacy_state(legacy, state) == ["memory.json"]
    assert migrate_legacy_state(legacy, state) == []


def test_conflict_keeps_destination(tmp_path: Path):
    legacy, state = _legacy(tmp_path)
    state.mkdir()
    (state / "memory.json").write_text("new", encoding="utf-8")
    (legacy / "memory.json").write_text("old", encoding="utf-8")
    assert migrate_legacy_state(legacy, state) == []
    assert (state / "memory.json").read_text(encoding="utf-8") == "new"
    assert (legacy / "memory.json").read_text(encoding="utf-8") == "old"


def test_missing_legacy_files(tmp_path: Path):
    assert migrate_legacy_state(tmp_path / "nope", tmp_path / "state") == []


def test_unreadable_legacy_file_does_not_raise(tmp_path: Path):
    legacy, state = _legacy(tmp_path)
    (legacy / "memory.json").mkdir()  # a directory where a file is expected
    assert migrate_legacy_state(legacy, state) == []


def test_never_raises_when_state_unwritable(tmp_path: Path):
    legacy, _ = _legacy(tmp_path)
    (legacy / "memory.json").write_text("{}", encoding="utf-8")
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    assert migrate_legacy_state(legacy, blocker / "state") == []
