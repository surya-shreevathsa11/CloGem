from __future__ import annotations

import io

from rich.console import Console
from rich.text import Text

from clogem.services.memory_commands import handle_memory_command
from clogem.state.memory import MemoryStore


def _run(tmp_path, cmd, project=None, global_=None, confirm=lambda *_: True):
    pstore = MemoryStore(str(tmp_path / "project.json"))
    gstore = MemoryStore(str(tmp_path / "global.json"))
    if project:
        pstore.save(project)
    if global_:
        gstore.save(global_)
    buf = io.StringIO()
    console = Console(file=buf, width=200, force_terminal=False)
    handled = handle_memory_command(
        cmd, project_store=pstore, global_store=gstore, console=console, Text=Text,
        MUTED="", LOG_WARN="", LOG_OK="", confirm=confirm,
    )
    return handled, buf.getvalue(), pstore, gstore


def test_not_a_memory_command(tmp_path):
    assert _run(tmp_path, "/memoryx")[0] is False
    assert _run(tmp_path, "/build x")[0] is False


def test_show_lists_numbered_entries_per_scope(tmp_path):
    handled, out, *_ = _run(tmp_path, "/memory", project={"stack": ["Py"], "constraints": ["No Docker"]}, global_={"preferences": ["Short answers"]})
    assert handled
    assert "This project" in out and "Everywhere" in out
    assert "1." in out and "Py" in out and "No Docker" in out and "Short answers" in out
    assert _run(tmp_path, "/memory show", project={"stack": ["Py"]})[1] == _run(tmp_path, "/memory", project={"stack": ["Py"]})[1]


def test_empty_memory_says_so(tmp_path):
    assert "nothing" in _run(tmp_path, "/memory")[1].lower()


def test_forget_removes_one_project_entry(tmp_path):
    _, out, p, _g = _run(tmp_path, "/memory forget 2", project={"stack": ["Py"], "constraints": ["No Docker"]})
    assert "No Docker" in out
    assert p.load()["constraints"] == [] and p.load()["stack"] == ["Py"]


def test_forget_bad_number_changes_nothing(tmp_path):
    _, out, p, _g = _run(tmp_path, "/memory forget 9", project={"stack": ["Py"]})
    assert "No entry" in out and p.load()["stack"] == ["Py"]
    assert "Usage" in _run(tmp_path, "/memory forget abc", project={"stack": ["Py"]})[1]


def test_forget_global_uses_its_own_numbering(tmp_path):
    _, out, p, g = _run(tmp_path, "/memory forget global 1", project={"stack": ["Py"]}, global_={"preferences": ["Short"]})
    assert g.load()["preferences"] == [] and p.load()["stack"] == ["Py"]


def test_clear_needs_confirmation_and_only_clears_this_project(tmp_path):
    _, _, p, g = _run(tmp_path, "/memory clear", project={"stack": ["Py"]}, global_={"stack": ["Go"]}, confirm=lambda *_: False)
    assert p.load()["stack"] == ["Py"]
    _, out, p, g = _run(tmp_path, "/memory clear", project={"stack": ["Py"]}, global_={"stack": ["Go"]}, confirm=lambda *_: True)
    assert p.load()["stack"] == [] and g.load()["stack"] == ["Go"]
