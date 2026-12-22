from __future__ import annotations

from clogem.state.turn_trace import begin_turn, end_turn, stage, write_last_turn


def test_stage_records_duration(tmp_path) -> None:
    begin_turn()
    with stage("router", provider="codex"):
        pass
    tr = end_turn(success=True)
    assert tr is not None
    assert len(tr.stages) == 1
    assert tr.stages[0].name == "router"
    assert tr.stages[0].provider == "codex"
    assert tr.stages[0].duration_ms >= 0


def test_write_last_turn_atomic(tmp_path) -> None:
    tr = begin_turn()
    with stage("build"):
        pass
    end_turn()
    path = write_last_turn(tr, str(tmp_path / "logs"))
    assert path is not None
    assert (tmp_path / "logs" / "last-turn.json").is_file()


def test_write_last_turn_redacts_errors_and_task_preview(tmp_path) -> None:
    import json

    tr = begin_turn(extra={"task_preview": "use sk-abcdefghijklmnopqrstuvwxyz123456"})
    try:
        with stage("build"):
            raise RuntimeError("bad key AIzaSyA1234567890abcdefghijklmnopqrstuv")
    except RuntimeError:
        pass
    end_turn()
    path = write_last_turn(tr, str(tmp_path / "logs"))
    raw = open(path, encoding="utf-8").read()
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in raw
    assert "AIzaSyA1234567890" not in raw
    assert "[REDACTED:openai]" in json.loads(raw)["extra"]["task_preview"]


def test_write_last_turn_default_dir_gets_gitignore(tmp_path) -> None:
    tr = begin_turn()
    end_turn()
    write_last_turn(tr, str(tmp_path / ".clogem" / "logs"))
    assert (tmp_path / ".clogem" / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_write_last_turn_also_keeps_per_turn_file(tmp_path) -> None:
    tr = begin_turn()
    end_turn()
    write_last_turn(tr, str(tmp_path / "logs"))
    assert (tmp_path / "logs" / "turns" / f"{tr.turn_id}.json").is_file()
    assert (tmp_path / "logs" / "last-turn.json").is_file()


def test_per_turn_files_pruned_to_newest_n(tmp_path, monkeypatch) -> None:
    import os

    monkeypatch.setenv("CLOGEM_LOG_KEEP_TURNS", "3")
    logs = tmp_path / "logs"
    ids = []
    for i in range(6):
        tr = begin_turn()
        end_turn()
        write_last_turn(tr, str(logs))
        p = logs / "turns" / f"{tr.turn_id}.json"
        os.utime(p, (1000 + i, 1000 + i))
        ids.append(tr.turn_id)
    names = sorted(x.name for x in (logs / "turns").iterdir())
    assert len(names) == 3
    assert f"{ids[5]}.json" in names and f"{ids[0]}.json" not in names
    assert (logs / "last-turn.json").is_file()


def test_keep_turns_invalid_falls_back_to_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CLOGEM_LOG_KEEP_TURNS", "nope")
    for _ in range(22):
        tr = begin_turn()
        end_turn()
        write_last_turn(tr, str(tmp_path / "logs"))
    assert len(list((tmp_path / "logs" / "turns").iterdir())) == 20


def test_turn_prune_failure_does_not_raise(tmp_path, monkeypatch) -> None:
    import os

    tr = begin_turn()
    end_turn()
    monkeypatch.setattr(os, "scandir", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert write_last_turn(tr, str(tmp_path / "logs")) is not None


import os
import stat
import sys

import pytest


@pytest.mark.skipif(sys.platform == "win32", reason="posix modes")
def test_turn_files_are_private(tmp_path) -> None:
    tr = begin_turn()
    end_turn()
    write_last_turn(tr, str(tmp_path / "logs"))
    turns = tmp_path / "logs" / "turns"
    assert stat.S_IMODE(os.stat(turns).st_mode) == 0o700
    f = turns / f"{tr.turn_id}.json"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "logs" / "last-turn.json").st_mode) == 0o600


def test_per_turn_write_failure_leaves_no_partial_file(tmp_path, monkeypatch) -> None:
    import clogem.state.turn_trace as tt

    tr = begin_turn()
    end_turn()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(tt.os, "replace", boom)
    tt._write_per_turn(tr, str(tmp_path), "{}")
    turns = tmp_path / "turns"
    assert not turns.exists() or list(turns.iterdir()) == []
