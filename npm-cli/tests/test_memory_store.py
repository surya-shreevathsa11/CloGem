from __future__ import annotations

from clogem.state.memory import MemoryStore


def test_memory_store_save_and_load_roundtrip(tmp_path):
    p = tmp_path / "memory.json"
    store = MemoryStore(str(p))
    store.save(
        {
            "stack": ["Python", "python", "FastAPI"],
            "constraints": ["No Docker", "no docker"],
            "decisions": ["Use pytest"],
            "notes": "keep this short",
        }
    )
    loaded = store.load()
    assert loaded["stack"] == ["Python", "FastAPI"]
    assert loaded["constraints"] == ["No Docker"]
    assert isinstance(loaded["decisions"], list) and loaded["decisions"]


def test_memory_store_format_for_prompt_empty():
    store = MemoryStore("unused.json")
    assert store.format_for_prompt({}) == ""


def test_memory_store_keeps_learned_preferences(tmp_path):
    p = tmp_path / "memory.json"
    store = MemoryStore(str(p))
    store.save(
        {
            "stack": [],
            "constraints": [],
            "decisions": [],
            "preferences": ["Keep answers short", "keep answers short"],
            "notes": "",
        }
    )
    loaded = store.load()
    assert loaded["preferences"] == ["Keep answers short"]
    block = store.format_for_prompt(loaded)
    assert "How this user wants you to work" in block
    assert "Keep answers short" in block


# ---- safe storage and scoping (#88) ----
import json
import os
import stat
import threading

import pytest

from clogem.state.memory import (
    MemoryStore,
    clear_memory,
    forget_entry,
    list_entries,
    project_memory_path,
    select_persists,
)


def test_save_is_private_atomic_and_keeps_a_backup(tmp_path):
    p = tmp_path / "memory.json"
    s = MemoryStore(str(p))
    s.save({"stack": ["one"]})
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    s.save({"stack": ["two"]})
    assert json.loads((tmp_path / "memory.json.bak").read_text())["stack"] == ["one"]
    assert stat.S_IMODE((tmp_path / "memory.json.bak").stat().st_mode) == 0o600
    assert [f.name for f in tmp_path.iterdir() if f.name.startswith(".mem")] == []


def test_failed_write_never_damages_the_existing_file(tmp_path, monkeypatch):
    p = tmp_path / "memory.json"
    s = MemoryStore(str(p))
    s.save({"stack": ["keep"]})
    monkeypatch.setattr(json, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        s.save({"stack": ["lost"]})
    monkeypatch.undo()
    assert MemoryStore(str(p)).load()["stack"] == ["keep"]
    assert [f.name for f in tmp_path.iterdir() if f.name.startswith(".mem")] == []


def test_corrupt_file_is_kept_reported_and_not_overwritten(tmp_path):
    p = tmp_path / "memory.json"
    p.write_text("{truncated")
    s = MemoryStore(str(p))
    mem = s.load()
    assert mem["stack"] == []
    assert s.load_error and "memory.json" in s.load_error
    kept = [f for f in tmp_path.iterdir() if ".corrupt-" in f.name]
    assert len(kept) == 1 and kept[0].read_text() == "{truncated"
    s.save({"stack": ["fresh"]})
    assert kept[0].exists()
    assert MemoryStore(str(p)).load()["stack"] == ["fresh"]


def test_concurrent_updates_are_not_lost(tmp_path):
    p = str(tmp_path / "memory.json")
    MemoryStore(p).save({})
    errors = []

    def work(i):
        try:
            MemoryStore(p).update(lambda m: m["stack"].append(f"item-{i}"))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert sorted(MemoryStore(p).load()["stack"]) == sorted(f"item-{i}" for i in range(12))


def test_entries_containing_secrets_are_refused(tmp_path):
    s = MemoryStore(str(tmp_path / "memory.json"))
    s.save({
        "stack": ["Python"],
        "notes": "deploy with key sk-abcdefghijklmnopqrstuvwxyz123456",
        "constraints": ["never commit .env", "password=hunter22"],
        "decisions": [{"text": "use token ghp_abcdefghijklmnopqrstuvwxyz0123456789", "date": "d"}],
    })
    got = s.load()
    blob = json.dumps(got)
    assert "sk-abcdefghijklmnop" not in blob and "hunter22" not in blob and "ghp_" not in blob
    assert got["stack"] == ["Python"] and got["constraints"] == ["never commit .env"]
    assert s.refused == 3


def test_prompt_block_is_framed_as_lower_priority_notes():
    block = MemoryStore("x").format_for_prompt({"constraints": ["Use tabs"]})
    low = block.lower()
    assert "earlier sessions" in low and "lower priority" in low and "never override" in low
    assert "Use tabs" in block


def test_project_memory_lives_in_the_state_dir_per_repo(tmp_path):
    a = project_memory_path(str(tmp_path / "a"))
    b = project_memory_path(str(tmp_path / "b"))
    assert a != b and os.path.basename(a) == "memory.json"
    assert os.sep + "repos" + os.sep in a


def test_list_forget_and_clear(tmp_path):
    mem = {"stack": ["Py"], "constraints": ["No Docker"], "decisions": [{"text": "Use pytest", "date": "d"}], "preferences": ["Short"], "notes": "line one\nline two"}
    rows = list_entries(mem)
    texts = [r[1] for r in rows]
    assert texts == ["Py", "Short", "No Docker", "[d] Use pytest", "line one", "line two"]
    n = next(i for i, t in enumerate(texts, 1) if t.startswith("No Docker"))
    ok, what = forget_entry(mem, n)
    assert ok and "No Docker" in what and mem["constraints"] == []
    assert forget_entry(mem, 99)[0] is False
    clear_memory(mem)
    assert list_entries(mem) == []


def test_model_suggestions_need_approval_and_secrets_never_pass():
    persists = [("note", "likes tabs"), ("constraints", "api_key=abcd1234efgh"), ("stack", "Rust")]
    asked = []

    def ask(kind, val):
        asked.append((kind, val))
        return kind == "stack"

    accepted, declined = select_persists(persists, interactive=True, ask=ask, auto=False)
    assert accepted == [("stack", "Rust")] and declined == 1  # the secret was dropped without asking
    assert ("constraints", "api_key=abcd1234efgh") not in asked
    assert select_persists(persists, interactive=False, ask=None, auto=False) == ([], 2)
    acc, dec = select_persists(persists, interactive=False, ask=None, auto=True)
    assert [k for k, _ in acc] == ["note", "stack"] and dec == 0
