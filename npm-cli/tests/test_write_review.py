from __future__ import annotations

import itertools
import shutil
import subprocess

import pytest

from clogem.safety.write_review import (
    approval_mode_from_env,
    git_status_map,
    review_and_decide,
)
from clogem.safety.write_safety import PlannedWrite, WritePlan


def _pw(rel, kind="ordinary", reason="", is_new=True, size=3):
    return PlannedWrite(rel, "/x/" + rel, "abc", kind, reason, is_new, size, "file")


class Script:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, prompt=""):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


def _run(items, *, interactive=True, assume_yes=False, god_mode=False, mode="session", state=None, answers=(), git=None):
    out = []
    inp = Script(*answers)
    state = {} if state is None else state
    approved, skipped = review_and_decide(
        WritePlan(items=items),
        repo_root="/x",
        interactive=interactive,
        assume_yes=assume_yes,
        god_mode=god_mode,
        approval_mode=mode,
        session_state=state,
        input_fn=inp,
        say=out.append,
        git_status_fn=git or (lambda root, rels: {}),
    )
    return approved, skipped, out, inp, state


@pytest.mark.parametrize(
    "val,exp",
    [(None, "session"), ("", "session"), ("1", "always"), ("TRUE", "always"), ("yes", "always"),
     ("on", "always"), ("always", "always"), ("0", "off"), ("false", "off"), ("No", "off"),
     ("off", "off"), ("never", "off"), ("weird", "session")],
)
def test_approval_mode_from_env(val, exp):
    assert approval_mode_from_env(val) == exp


def test_blocked_always_skipped_with_reason():
    for kw in ({"interactive": True, "assume_yes": True, "god_mode": True}, {"interactive": False}):
        approved, skipped, out, inp, _ = _run([_pw("a", "blocked", "outside workspace")], mode="off", **kw)
        assert approved == [] and len(skipped) == 1
        assert any("outside workspace" in line for line in out)
        assert inp.prompts == []


@pytest.mark.parametrize("interactive,assume_yes,god", list(itertools.product([True, False], repeat=3)))
@pytest.mark.parametrize("mode", ["session", "always", "off"])
def test_protected_matrix(interactive, assume_yes, god, mode):
    item = _pw(".env", "protected", "credentials")
    approved, skipped, out, inp, _ = _run(
        [item], interactive=interactive, assume_yes=assume_yes, god_mode=god, mode=mode, answers=["y"]
    )
    if interactive:
        assert approved == [item] and len(inp.prompts) == 1
    else:
        assert approved == [] and skipped == [item] and inp.prompts == []
        assert any(
            "Skipped protected file .env (credentials): needs interactive approval; --yes and god mode do not approve it"
            in line
            for line in out
        )


@pytest.mark.parametrize("ans", ["", "n", "N", "no", "x"])
def test_protected_default_no(ans):
    item = _pw(".env", "protected", "credentials")
    approved, skipped, *_ = _run([item], answers=[ans])
    assert approved == [] and skipped == [item]


def test_protected_asked_per_item_never_remembered():
    a, b = _pw(".env", "protected", "credentials"), _pw("yarn.lock", "protected", "lockfile")
    state = {}
    approved, skipped, _, inp, _ = _run([a, b], answers=["y", "n"], state=state)
    assert approved == [a] and skipped == [b] and len(inp.prompts) == 2
    approved, _, _, inp, _ = _run([a], answers=["yes"], state=state)
    assert approved == [a] and len(inp.prompts) == 1


def test_protected_eof_is_no():
    approved, skipped, *_ = _run([_pw(".env", "protected", "credentials")], answers=[])
    assert approved == []


@pytest.mark.parametrize("interactive,assume_yes,god", list(itertools.product([True, False], repeat=3)))
def test_ordinary_off_never_asks(interactive, assume_yes, god):
    item = _pw("a.py")
    approved, _, _, inp, _ = _run([item], interactive=interactive, assume_yes=assume_yes, god_mode=god, mode="off")
    assert approved == [item] and inp.prompts == []


@pytest.mark.parametrize("assume_yes,god", [(True, False), (False, True), (False, False), (True, True)])
def test_ordinary_session_interactive(assume_yes, god):
    item = _pw("a.py")
    approved, _, _, inp, _ = _run([item], assume_yes=assume_yes, god_mode=god, answers=["y"])
    assert approved == [item]
    assert len(inp.prompts) == (0 if (assume_yes or god) else 1)


def test_ordinary_session_noninteractive_approved():
    item = _pw("a.py")
    approved, _, _, inp, _ = _run([item], interactive=False)
    assert approved == [item] and inp.prompts == []


def test_ordinary_session_default_yes_and_remembered():
    item = _pw("a.py")
    state = {}
    approved, _, _, inp, _ = _run([item], answers=[""], state=state)
    assert approved == [item] and len(inp.prompts) == 1 and state["ordinary_approved"] is True
    approved, _, _, inp, _ = _run([item], answers=[], state=state)
    assert approved == [item] and inp.prompts == []


def test_ordinary_session_no_skips_all_and_is_remembered():
    items = [_pw("a.py"), _pw("b.py")]
    state = {}
    approved, skipped, _, inp, _ = _run(items, answers=["n"], state=state)
    assert approved == [] and skipped == items and len(inp.prompts) == 1
    assert state["ordinary_approved"] is False
    approved, skipped, *_ = _run(items, answers=["y"], state=state)
    assert approved == [] and skipped == items


def test_ordinary_always_asks_each_response_and_ignores_memory():
    item = _pw("a.py")
    state = {"ordinary_approved": True}
    approved, _, _, inp, _ = _run([item], mode="always", answers=["y"], state=state)
    assert approved == [item] and len(inp.prompts) == 1
    approved, skipped, *_ = _run([item], mode="always", answers=["n"], state=state)
    assert approved == [] and skipped == [item]


@pytest.mark.parametrize("assume_yes,god,ok", [(True, False, True), (False, True, True), (False, False, False)])
def test_ordinary_always_noninteractive(assume_yes, god, ok):
    item = _pw("a.py")
    approved, skipped, out, inp, _ = _run(
        [item], interactive=False, assume_yes=assume_yes, god_mode=god, mode="always"
    )
    assert inp.prompts == []
    assert (approved == [item]) is ok
    if not ok:
        assert skipped == [item] and any("a.py" in line for line in out)


def test_mixed_response_protected_and_ordinary():
    p, o = _pw(".env", "protected", "credentials"), _pw("a.py")
    approved, skipped, _, inp, _ = _run([p, o], interactive=False)
    assert approved == [o] and skipped == [p]


def test_summary_table_lists_everything():
    items = [
        _pw("new.py", size=10),
        _pw("old.py", is_new=False, size=2048),
        _pw(".env", "protected", "credentials", is_new=False),
        _pw("bad", "blocked", "outside workspace"),
    ]
    git = lambda root, rels: {"old.py": "modified"}
    _, _, out, *_ = _run(items, interactive=False, git=git)
    text = "\n".join(out)
    for needle in ("new.py", "old.py", ".env", "bad", "new", "modified", "credentials", "BLOCKED", "outside workspace"):
        assert needle in text
    assert "10 B" in text


def test_summary_git_unavailable_for_existing_files():
    items = [_pw("old.py", is_new=False), _pw("new.py")]
    _, _, out, *_ = _run(items, interactive=False, git=lambda root, rels: None)
    text = "\n".join(out)
    assert "git status unavailable" in text


def test_summary_clean_existing_file():
    _, _, out, *_ = _run([_pw("old.py", is_new=False)], interactive=False, git=lambda r, p: {})
    assert "clean" in "\n".join(out)


def test_review_never_writes(tmp_path):
    item = PlannedWrite("a.py", str(tmp_path / "a.py"), "x", "ordinary", "", True, 1, "file")
    review_and_decide(
        WritePlan(items=[item]), repo_root=str(tmp_path), interactive=False, assume_yes=True,
        god_mode=False, approval_mode="off", session_state={}, input_fn=input, say=lambda s: None,
    )
    assert list(tmp_path.iterdir()) == []


# ---- git_status_map ----------------------------------------------------------

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git missing")


def _git(root, *args):
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True,
        capture_output=True,
    )


@needs_git
def test_git_status_map(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "tracked.txt").write_text("a")
    (tmp_path / "clean.txt").write_text("a")
    (tmp_path / "staged.txt").write_text("a")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "init")
    (tmp_path / "tracked.txt").write_text("b")
    (tmp_path / "staged.txt").write_text("b")
    _git(tmp_path, "add", "staged.txt")
    (tmp_path / "new.txt").write_text("n")
    m = git_status_map(str(tmp_path), ["tracked.txt", "clean.txt", "staged.txt", "new.txt"])
    assert m["tracked.txt"] == "modified"
    assert m["staged.txt"] == "staged"
    assert m["new.txt"] == "untracked"
    assert "clean.txt" not in m


@needs_git
def test_git_status_map_subdir_workspace(tmp_path):
    _git(tmp_path, "init", "-q")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "x.txt").write_text("a")
    m = git_status_map(str(sub), ["x.txt"])
    assert m == {"x.txt": "untracked"}


def test_git_status_map_not_a_repo(tmp_path):
    assert git_status_map(str(tmp_path), ["a"]) == {}
    assert git_status_map(str(tmp_path / "missing"), ["a"]) == {}
    assert git_status_map(str(tmp_path), []) == {}


def test_git_status_map_git_missing(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", boom)
    assert git_status_map(str(tmp_path), ["a"]) == {}
