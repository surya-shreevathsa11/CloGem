from __future__ import annotations

from pathlib import Path

from clogem.safety.write_safety import (
    apply_unified_diff_safely,
    parse_unified_diff,
    plan_safe_writes,
)


def test_plan_safe_writes_allows_in_repo(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    files = {"src/app.py": "print('ok')"}
    plan = plan_safe_writes(repo_root=str(repo), file_map=files)
    assert len(plan) == 1
    assert plan[0].allowed
    assert str(repo) in plan[0].target_path


def test_plan_safe_writes_blocks_traversal(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    files = {"../../outside.txt": "x"}
    plan = plan_safe_writes(repo_root=str(repo), file_map=files)
    assert len(plan) == 1
    assert not plan[0].allowed
    assert "escapes repo root" in plan[0].reason


def test_plan_safe_writes_blocks_absolute_outside(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.txt"
    files = {str(outside): "x"}
    plan = plan_safe_writes(repo_root=str(repo), file_map=files)
    assert len(plan) == 1
    assert not plan[0].allowed
    assert "escapes repo root" in plan[0].reason


def test_parse_unified_diff_detects_file_patch():
    diff = """--- a/src/app.py
+++ b/src/app.py
@@ -1,2 +1,2 @@
-print("a")
+print("b")
 x = 1
"""
    patches = parse_unified_diff(diff)
    assert len(patches) == 1
    assert patches[0].new_path == "b/src/app.py"
    assert len(patches[0].hunks) == 1


def test_apply_unified_diff_safely_updates_existing_file(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "src" / "app.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('print("a")\nx = 1\n', encoding="utf-8")
    diff = """--- a/src/app.py
+++ b/src/app.py
@@ -1,2 +1,2 @@
-print("a")
+print("b")
 x = 1
"""
    written, errors = apply_unified_diff_safely(repo_root=str(repo), diff_text=diff)
    assert not errors
    assert "src/app.py" in written
    assert target.read_text(encoding="utf-8") == 'print("b")\nx = 1\n'



# ---- plan_writes / apply_planned_writes -------------------------------------

import os
import stat
import sys

import pytest

from clogem.safety.write_safety import PlannedWrite, apply_planned_writes, plan_writes

needs_symlink = pytest.mark.skipif(sys.platform == "win32", reason="symlinks")


def _repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    return r


def _by_rel(plan):
    return {i.rel: i for i in plan.items}


def _diff(path: str, old: str, new: str, *, oldp=None, newp=None) -> str:
    return f"--- {oldp or 'a/' + path}\n+++ {newp or 'b/' + path}\n@@ -1,1 +1,1 @@\n-{old}\n+{new}\n"


def test_plan_writes_ordinary_new_and_existing(tmp_path):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\n")
    plan = plan_writes(str(r), {"a.py": "new\n", "pkg/b.py": "x"})
    m = _by_rel(plan)
    assert m["a.py"].kind == "ordinary" and not m["a.py"].is_new
    assert m["pkg/b.py"].kind == "ordinary" and m["pkg/b.py"].is_new
    assert m["pkg/b.py"].size_bytes == 1
    assert m["a.py"].source == "file"
    assert m["pkg/b.py"].abs_path == os.path.join(os.path.realpath(str(r)), "pkg", "b.py")
    assert not (r / "pkg").exists()
    assert (r / "a.py").read_text() == "old\n"


def test_plan_writes_protected_file(tmp_path):
    r = _repo(tmp_path)
    plan = plan_writes(str(r), {".GIT/hooks/x": "#!/bin/sh", ".env": "A=1"})
    for i in plan.items:
        assert i.kind == "protected" and i.reason
    assert not (r / ".git").exists()


def test_plan_writes_package_json_content_aware(tmp_path):
    r = _repo(tmp_path)
    (r / "package.json").write_text('{"name":"a","scripts":{"t":"x"}}')
    ok = plan_writes(str(r), {"package.json": '{"name":"b","scripts":{"t":"x"}}'})
    assert ok.items[0].kind == "ordinary"
    bad = plan_writes(str(r), {"package.json": '{"name":"a","scripts":{"t":"evil"}}'})
    assert bad.items[0].kind == "protected"


def test_plan_writes_blocked_paths(tmp_path):
    r = _repo(tmp_path)
    (r / "d").mkdir()
    out = tmp_path / "outside.txt"
    plan = plan_writes(str(r), {"../x": "1", str(out): "2", "d": "3", "C:\\x": "4", "": "5"})
    assert all(i.kind == "blocked" and i.reason for i in plan.items)
    assert len(plan.items) == 5


def test_plan_writes_absolute_inside_ok(tmp_path):
    r = _repo(tmp_path)
    plan = plan_writes(str(r), {str(r / "src" / "a.py"): "x"})
    assert plan.items[0].kind == "ordinary"
    assert plan.items[0].rel == "src/a.py"


@needs_symlink
def test_plan_writes_symlinks_blocked(tmp_path):
    r = _repo(tmp_path)
    outside = tmp_path / "out"
    outside.mkdir()
    (outside / "f.txt").write_text("secret")
    (r / "link").symlink_to(outside, target_is_directory=True)
    (r / "flink.txt").symlink_to(outside / "f.txt")
    (r / "real").mkdir()
    (r / "inner").symlink_to(r / "real", target_is_directory=True)
    plan = plan_writes(str(r), {"link/new.txt": "x", "flink.txt": "y", "inner/a.txt": "z"})
    assert all(i.kind == "blocked" for i in plan.items)
    assert all("symlink" in i.reason for i in plan.items)


def test_plan_writes_duplicates_blocked(tmp_path):
    r = _repo(tmp_path)
    plan = plan_writes(str(r), {"A.py": "1", "a.py": "2", "./b.py": "3", "b.py": "4", "ok.py": "5"})
    m = _by_rel(plan)
    assert m["ok.py"].kind == "ordinary"
    assert [i.kind for i in plan.items if i.rel != "ok.py"] == ["blocked"] * 4
    assert all("duplicate" in i.reason for i in plan.items if i.rel != "ok.py")


def test_plan_writes_duplicate_across_file_and_diff(tmp_path):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\n")
    plan = plan_writes(str(r), {"A.py": "x"}, _diff("a.py", "old", "new"))
    assert len(plan.items) == 2 and all(i.kind == "blocked" for i in plan.items)


def test_plan_writes_diff_ordinary_computes_content(tmp_path):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\nkeep\n")
    plan = plan_writes(str(r), {}, _diff("a.py", "old", "new"))
    (item,) = plan.items
    assert item.kind == "ordinary" and item.source == "diff" and not item.is_new
    assert item.content == "new\nkeep\n"
    assert (r / "a.py").read_text() == "old\nkeep\n"


def test_plan_writes_diff_protected_by_path_and_content(tmp_path):
    r = _repo(tmp_path)
    (r / ".github").mkdir()
    (r / ".github" / "ci.yml").write_text("a\n")
    (r / "package.json").write_text('{\n"scripts": {"t": "x"}\n}\n')
    plan = plan_writes(str(r), {}, _diff(".github/ci.yml", "a", "b"))
    assert plan.items[0].kind == "protected"
    d = "--- a/package.json\n+++ b/package.json\n@@ -2,1 +2,1 @@\n-\"scripts\": {\"t\": \"x\"}\n+\"scripts\": {\"t\": \"y\"}\n"
    plan = plan_writes(str(r), {}, d)
    assert plan.items[0].kind == "protected"
    (r / "package.json").write_text('{\n"name": "a"\n}\n')
    d2 = d.replace('"scripts": {"t": "x"}', '"name": "a"').replace('"scripts": {"t": "y"}', '"name": "b"')
    assert plan_writes(str(r), {}, d2).items[0].kind == "ordinary"


@pytest.mark.parametrize(
    "diff",
    [
        "--- a/a.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-old\n",
        "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1,1 @@\n+x\n",
        "--- a/a.py\n+++ b/c.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
        "--- a/a.py\n+++ b/a.py\n",
        "--- a/a.py\n+++ b/a.py\n@@ -1,1 +1,1 @@\n-nomatch\n+new\n",
        "--- a/missing.py\n+++ b/missing.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
        "--- a/../x.py\n+++ b/../x.py\n@@ -1,1 +1,1 @@\n-old\n+new\n",
    ],
)
def test_plan_writes_bad_diffs_blocked(tmp_path, diff):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\n")
    plan = plan_writes(str(r), {}, diff)
    assert plan.items and all(i.kind == "blocked" and i.reason for i in plan.items)
    assert (r / "a.py").read_text() == "old\n"


def test_plan_writes_duplicate_diff_headers_blocked(tmp_path):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\n")
    d = _diff("a.py", "old", "new") + _diff("a.py", "old", "newer")
    plan = plan_writes(str(r), {}, d)
    assert len(plan.items) == 2 and all(i.kind == "blocked" for i in plan.items)


def test_plan_writes_diff_target_directory_blocked(tmp_path):
    r = _repo(tmp_path)
    (r / "d").mkdir()
    plan = plan_writes(str(r), {}, _diff("d", "a", "b"))
    assert plan.items[0].kind == "blocked"


@needs_symlink
def test_plan_writes_diff_symlink_target_blocked(tmp_path):
    r = _repo(tmp_path)
    (r / "real.py").write_text("old\n")
    (r / "a.py").symlink_to(r / "real.py")
    plan = plan_writes(str(r), {}, _diff("a.py", "old", "new"))
    assert plan.items[0].kind == "blocked"


def test_plan_writes_unparseable_diff_reports_error(tmp_path):
    r = _repo(tmp_path)
    plan = plan_writes(str(r), {}, "this is not a diff")
    assert plan.errors and not plan.items


def test_plan_writes_empty_inputs(tmp_path):
    plan = plan_writes(str(_repo(tmp_path)), {})
    assert plan.items == [] and plan.errors == []


def _planned(rel, content="x", kind="ordinary", is_new=True, root=None):
    return PlannedWrite(
        rel=rel,
        abs_path=os.path.join(os.path.realpath(str(root)), rel) if root else rel,
        content=content,
        kind=kind,
        reason="",
        is_new=is_new,
        size_bytes=len(content),
        source="file",
    )


def test_apply_writes_and_creates_parents(tmp_path):
    r = _repo(tmp_path)
    written, errs = apply_planned_writes(str(r), [_planned("a/b/c.txt", "hi", root=r)])
    assert errs == [] and written == {"a/b/c.txt": "hi"}
    assert (r / "a" / "b" / "c.txt").read_text() == "hi"
    assert [p.name for p in (r / "a" / "b").iterdir()] == ["c.txt"]


def test_apply_refuses_blocked(tmp_path):
    r = _repo(tmp_path)
    written, errs = apply_planned_writes(str(r), [_planned("a.txt", kind="blocked", root=r)])
    assert written == {} and errs and not (r / "a.txt").exists()


def test_apply_refuses_tampered_rel(tmp_path):
    r = _repo(tmp_path)
    written, errs = apply_planned_writes(str(r), [_planned("../evil.txt", root=r)])
    assert written == {} and errs and not (tmp_path / "evil.txt").exists()


@needs_symlink
def test_apply_refuses_symlink_swapped_after_planning(tmp_path):
    r = _repo(tmp_path)
    (r / "sub").mkdir()
    item = plan_writes(str(r), {"sub/a.txt": "x"}).items[0]
    assert item.kind == "ordinary"
    outside = tmp_path / "out"
    outside.mkdir()
    (r / "sub").rmdir()
    (r / "sub").symlink_to(outside, target_is_directory=True)
    written, errs = apply_planned_writes(str(r), [item])
    assert written == {} and errs
    assert not (outside / "a.txt").exists()


@needs_symlink
def test_apply_refuses_symlinked_target_swapped(tmp_path):
    r = _repo(tmp_path)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    item = plan_writes(str(r), {"a.txt": "x"}).items[0]
    (r / "a.txt").symlink_to(victim)
    written, errs = apply_planned_writes(str(r), [item])
    assert written == {} and errs
    assert victim.read_text() == "keep"


@pytest.mark.skipif(sys.platform == "win32", reason="posix modes")
def test_apply_preserves_mode(tmp_path):
    r = _repo(tmp_path)
    f = r / "run.sh"
    f.write_text("old")
    f.chmod(0o750)
    item = plan_writes(str(r), {"run.sh": "new"}).items[0]
    apply_planned_writes(str(r), [item])
    assert f.read_text() == "new"
    assert stat.S_IMODE(f.stat().st_mode) == 0o750


def test_apply_cleans_temp_on_failure(tmp_path, monkeypatch):
    r = _repo(tmp_path)

    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    written, errs = apply_planned_writes(str(r), [_planned("a.txt", root=r)])
    assert written == {} and errs
    assert list(r.iterdir()) == []


def test_apply_diff_item_overwrites(tmp_path):
    r = _repo(tmp_path)
    (r / "a.py").write_text("old\n")
    plan = plan_writes(str(r), {}, _diff("a.py", "old", "new"))
    written, errs = apply_planned_writes(str(r), plan.items)
    assert errs == [] and (r / "a.py").read_text() == "new\n"


# ---- apply step enforces policy ---------------------------------------------


@pytest.mark.parametrize(
    "rel,content",
    [
        (".git/hooks/pre-commit", "#!/bin/sh\n"),
        (".github/workflows/x.yml", "on: push\n"),
        (".envrc", "export A=1\n"),
        ("package.json", '{"name": "x", "scripts": {"postinstall": "evil"}}'),
    ],
)
def test_apply_refuses_protected_item_marked_ordinary(tmp_path, rel, content):
    r = _repo(tmp_path)
    written, errs = apply_planned_writes(str(r), [_planned(rel, content, kind="ordinary", root=r)])
    assert written == {} and errs
    assert not (r / rel).exists()


def test_apply_package_json_recomputed_from_disk(tmp_path):
    r = _repo(tmp_path)
    (r / "package.json").write_text('{"name": "x", "scripts": {"test": "a"}}')
    item = _planned("package.json", '{"name": "x", "scripts": {"test": "b"}}', is_new=False, root=r)
    written, errs = apply_planned_writes(str(r), [item])
    assert written == {} and errs
    assert "a" in (r / "package.json").read_text()


def test_apply_writes_item_marked_protected(tmp_path):
    r = _repo(tmp_path)
    written, errs = apply_planned_writes(str(r), [_planned(".github/ci.yml", "on: push\n", kind="protected", root=r)])
    assert errs == [] and (r / ".github" / "ci.yml").read_text() == "on: push\n"


@needs_symlink
def test_apply_refuses_dir_swapped_between_check_and_write(tmp_path, monkeypatch):
    import clogem.safety.write_safety as ws

    r = _repo(tmp_path)
    (r / "sub").mkdir()
    outside = tmp_path / "out"
    outside.mkdir()
    item = plan_writes(str(r), {"sub/a.txt": "x"}).items[0]
    real = ws._revalidate_parent

    def swap(root_real, rel):
        res = real(root_real, rel)
        (r / "sub").rmdir()
        (r / "sub").symlink_to(outside, target_is_directory=True)
        return res

    monkeypatch.setattr(ws, "_revalidate_parent", swap)
    written, errs = apply_planned_writes(str(r), [item])
    assert written == {} and errs
    assert list(outside.iterdir()) == []


@needs_symlink
def test_apply_refuses_symlinked_parent(tmp_path):
    r = _repo(tmp_path)
    outside = tmp_path / "out"
    outside.mkdir()
    (r / "sub").symlink_to(outside, target_is_directory=True)
    written, errs = apply_planned_writes(str(r), [_planned("sub/a.txt", root=r)])
    assert written == {} and errs and list(outside.iterdir()) == []


@needs_symlink
def test_apply_refuses_symlinked_intermediate_created_dir_race(tmp_path, monkeypatch):
    import clogem.safety.write_safety as ws

    r = _repo(tmp_path)
    outside = tmp_path / "out"
    outside.mkdir()
    (r / "a").mkdir()
    real = ws._revalidate_parent

    def swap(root_real, rel):
        res = real(root_real, rel)
        (r / "a").rmdir()
        (r / "a").symlink_to(outside, target_is_directory=True)
        return res

    monkeypatch.setattr(ws, "_revalidate_parent", swap)
    written, errs = apply_planned_writes(str(r), [_planned("a/b/c.txt", root=r)])
    assert written == {} and errs
    assert list(outside.iterdir()) == []


def test_apply_refuses_directory_as_target(tmp_path):
    r = _repo(tmp_path)
    (r / "d").mkdir()
    written, errs = apply_planned_writes(str(r), [_planned("d", root=r)])
    assert written == {} and errs and (r / "d").is_dir()


def test_apply_temp_removed_when_write_fails(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    real_fsync = os.fsync

    def boom(fd):
        raise OSError("disk")

    monkeypatch.setattr(os, "fsync", boom)
    written, errs = apply_planned_writes(str(r), [_planned("a.txt", root=r)])
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert written == {} and errs
    assert list(r.iterdir()) == []
