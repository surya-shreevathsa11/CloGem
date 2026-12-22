from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from clogem.core.keystore import (
    ALLOWED_NAMES,
    load_into_environ,
    permission_problems,
    read_values,
    remove_value,
    set_value,
    write_values,
)
from clogem.core.paths import config_dir


def test_config_dir_follows_overrides_and_platforms(tmp_path):
    home = tmp_path / "h"
    assert config_dir(home, {}, "linux") == home / ".config" / "clogem"
    assert config_dir(home, {"XDG_CONFIG_HOME": str(tmp_path / "x")}, "linux") == tmp_path / "x" / "clogem"
    assert config_dir(home, {"CLOGEM_CONFIG_DIR": str(tmp_path / "c")}, "linux") == tmp_path / "c"
    assert config_dir(home, {"APPDATA": str(tmp_path / "a")}, "win32") == tmp_path / "a" / "clogem"
    assert config_dir(home, {}, "darwin") == home / ".config" / "clogem"


def test_file_and_dir_are_private_after_saving(tmp_path):
    p = tmp_path / "cfg" / "env"
    set_value("OPENAI_API_KEY", "sk-abcdefghijklmnopqrstuvwxyz123456", path=p)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert read_values(p) == {"OPENAI_API_KEY": "sk-abcdefghijklmnopqrstuvwxyz123456"}


def test_values_roundtrip_with_odd_characters_and_other_keys_are_kept(tmp_path):
    p = tmp_path / "env"
    set_value("GEMINI_API_KEY", 'AIza=with"quotes\'and#hash $x', path=p)
    set_value("XAI_API_KEY", "xai-abcdefghijklmnopqrstuvwxyz", path=p)
    got = read_values(p)
    assert got["GEMINI_API_KEY"] == 'AIza=with"quotes\'and#hash $x'
    assert got["XAI_API_KEY"] == "xai-abcdefghijklmnopqrstuvwxyz"
    remove_value("XAI_API_KEY", path=p)
    assert list(read_values(p)) == ["GEMINI_API_KEY"]


def test_only_known_names_with_single_line_values_are_accepted(tmp_path):
    p = tmp_path / "env"
    with pytest.raises(ValueError):
        set_value("LD_PRELOAD", "/tmp/x.so", path=p)
    with pytest.raises(ValueError):
        set_value("OPENAI_API_KEY", "a\nb", path=p)
    assert "OPENAI_API_KEY" in ALLOWED_NAMES and "PATH" not in ALLOWED_NAMES


def test_hand_edited_file_is_read_defensively(tmp_path):
    p = tmp_path / "env"
    p.write_text(
        "# comment\n\nOPENAI_API_KEY='sk-quoted'\nLD_PRELOAD=/evil.so\nnot a line\nXAI_API_KEY=xai-1\n=oops\n",
        encoding="utf-8",
    )
    os.chmod(p, 0o600)
    assert read_values(p) == {"OPENAI_API_KEY": "sk-quoted", "XAI_API_KEY": "xai-1"}
    assert read_values(tmp_path / "missing") == {}


def test_loose_permissions_are_reported_and_repaired_on_read(tmp_path):
    p = tmp_path / "cfg" / "env"
    p.parent.mkdir()
    p.write_text("OPENAI_API_KEY=sk-x\n")
    os.chmod(p, 0o664)
    os.chmod(p.parent, 0o755)
    problems = permission_problems(p)
    assert any("readable by others" in x for x in problems)
    env: dict = {}
    result = load_into_environ(env, path=p)
    assert result.repaired and result.warnings
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert permission_problems(p) == []
    assert env["OPENAI_API_KEY"] == "sk-x"


def test_environment_variables_win_over_the_file(tmp_path):
    p = tmp_path / "env"
    set_value("OPENAI_API_KEY", "from-file", path=p)
    set_value("XAI_API_KEY", "xai-file", path=p)
    env = {"OPENAI_API_KEY": "from-env"}
    result = load_into_environ(env, path=p)
    assert env == {"OPENAI_API_KEY": "from-env", "XAI_API_KEY": "xai-file"}
    assert result.loaded == ["XAI_API_KEY"]
    blank = {"OPENAI_API_KEY": "  "}
    load_into_environ(blank, path=p)
    assert blank["OPENAI_API_KEY"] == "from-file"


def test_write_is_atomic_and_leaves_no_temp_files(tmp_path, monkeypatch):
    p = tmp_path / "env"
    write_values(p, {"OPENAI_API_KEY": "a"})
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        write_values(p, {"OPENAI_API_KEY": "b"})
    monkeypatch.undo()
    assert read_values(p)["OPENAI_API_KEY"] == "a"
    assert [f.name for f in tmp_path.iterdir()] == ["env"]
