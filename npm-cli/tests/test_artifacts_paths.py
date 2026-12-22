import os

from clogem.integrations.artifacts import resolve_written_paths


def test_resolve_relative_against_root(tmp_path):
    out = resolve_written_paths(str(tmp_path), ["app.py", "sub/x.js"])
    assert out == [str(tmp_path / "app.py"), str(tmp_path / "sub" / "x.js")]


def test_resolve_keeps_absolute_and_skips_blank(tmp_path):
    ab = str(tmp_path / "a.py")
    assert resolve_written_paths("/other", [ab, "  ", ""]) == [ab]


def test_resolve_normalizes_backslashes_and_dots(tmp_path):
    out = resolve_written_paths(str(tmp_path), ["sub\\a.py", "./b.py"])
    assert out == [str(tmp_path / "sub" / "a.py"), str(tmp_path / "b.py")]
    assert all(os.path.isabs(p) for p in out)
