from __future__ import annotations

from clogem.state.disclosure import DISCLOSURE_TEXT, mark_shown, should_show


def test_shown_once_per_state_folder(tmp_path):
    assert should_show(str(tmp_path))
    mark_shown(str(tmp_path))
    assert not should_show(str(tmp_path))
    assert should_show(str(tmp_path / "other"))


def test_unwritable_state_never_raises(tmp_path):
    f = tmp_path / "file"
    f.write_text("x")
    mark_shown(str(f / "sub"))  # parent is a file
    assert should_show(str(f / "sub"))


def test_text_says_what_goes_where():
    low = DISCLOSURE_TEXT.lower()
    for word in ("codex", "gemini", "grok", ".env", "redact", "@", "nothing else"):
        assert word in low
