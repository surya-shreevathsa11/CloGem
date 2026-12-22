from __future__ import annotations

import pytest

from clogem.core.config_loader import load_settings, set_user_config_value
from clogem.services.permissions import decide, normalize


def _decide(**kw):
    saved = []
    base = dict(
        god_mode=False, env_value=None, saved="", trusted=True, require_trust=True, interactive=True,
        ask=lambda: (True, True), save=saved.append,
    )
    base.update(kw)
    return decide(**base), saved


def test_normalize_accepts_words_and_rejects_nonsense():
    assert [normalize(x) for x in ("yes", "Y", "true", "no", "off", "ask", "", "maybe", None)] == [
        "yes", "yes", "yes", "no", "no", "ask", "", "", ""
    ]


def test_fresh_install_asks_and_remembers_a_yes():
    d, saved = _decide()
    assert d.granted is True and d.source == "asked" and saved == ["yes"]


def test_answer_is_not_saved_when_the_user_does_not_want_that():
    d, saved = _decide(ask=lambda: (False, False))
    assert d.granted is False and saved == []


def test_no_is_remembered_too():
    d, saved = _decide(ask=lambda: (False, True))
    assert d.granted is False and saved == ["no"]


def test_saved_yes_is_used_without_asking_in_a_trusted_folder():
    d, saved = _decide(saved="yes", ask=lambda: pytest.fail("asked"))
    assert d.granted is True and d.source == "saved" and saved == []


def test_saved_yes_does_not_carry_into_an_untrusted_folder():
    d, saved = _decide(saved="yes", trusted=False, ask=lambda: (False, True))
    assert d.granted is False and saved == []  # asked again, and the stored yes was not overwritten
    d2, _ = _decide(saved="yes", trusted=False, interactive=False)
    assert d2.granted is False and "not trusted" in d2.note.lower()


def test_saved_no_is_respected_everywhere():
    d, _ = _decide(saved="no", ask=lambda: pytest.fail("asked"))
    assert d.granted is False


def test_ask_setting_asks_every_session_and_saves_nothing():
    d, saved = _decide(saved="ask", ask=lambda: (True, True))
    assert d.granted is True and saved == []


def test_non_interactive_without_an_answer_is_denied_with_a_note():
    d, _ = _decide(interactive=False)
    assert d.granted is False and d.source == "denied" and "CLOGEM_AUTO_PERMISSIONS" in d.note


def test_environment_and_god_mode_win_and_never_save():
    d, saved = _decide(env_value=False, saved="yes")
    assert d.granted is False and d.source == "env" and saved == []
    d, saved = _decide(god_mode=True, env_value=False, trusted=False)
    assert d.granted is True and d.source == "god-mode" and saved == []


def test_local_commands_do_not_need_a_trusted_folder():
    d, _ = _decide(saved="yes", trusted=False, require_trust=False, ask=lambda: pytest.fail("asked"))
    assert d.granted is True


# ---- saving the answer in the user's config file ----
def test_config_value_is_written_privately_and_keeps_the_rest(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLOGEM_CONFIG_DIR", str(cfg))
    (cfg).mkdir()
    (cfg / "config.toml").write_text('# mine\nbuild_timeout_sec = 55\n\n[profile.fast]\nvector_rag = false\n')
    set_user_config_value("auto_permissions", "yes")
    text = (cfg / "config.toml").read_text()
    assert text.startswith("# mine\nbuild_timeout_sec = 55\n")
    assert text.index('auto_permissions = "yes"') < text.index("[profile.fast]")
    assert oct((cfg / "config.toml").stat().st_mode & 0o777) == "0o600"
    set_user_config_value("auto_permissions", "no")
    assert (cfg / "config.toml").read_text().count("auto_permissions") == 1
    assert 'auto_permissions = "no"' in (cfg / "config.toml").read_text()


def test_saved_values_load_into_settings_and_show_in_config(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_CONFIG_DIR", str(tmp_path / "c"))
    set_user_config_value("auto_permissions", "yes")
    set_user_config_value("local_commands", "ask")
    s, sources = load_settings(cwd=str(tmp_path))
    assert s.auto_permissions == "yes" and s.local_commands == "ask"
    assert s.as_dict()["auto_permissions"] == "yes"
    assert any(x.startswith("user:") for x in sources)


def test_config_writer_rejects_unknown_keys_and_odd_values(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOGEM_CONFIG_DIR", str(tmp_path / "c"))
    with pytest.raises(ValueError):
        set_user_config_value("not_a_setting", "x")
    with pytest.raises(ValueError):
        set_user_config_value("auto_permissions", 'yes"\nevil = 1')


# ---- through the REPL ----
def _repl(tmp_path, script, cfg, **env):
    from test_integration_cli import _run_cli
    from test_workspace_cli import PKG, _bin, _env

    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return _run_cli(PKG, script + "\n/exit\n", _bin(tmp_path), cwd=work,
                    extra_env=_env(tmp_path, CLOGEM_CONFIG_DIR=str(cfg), **env))


def test_permissions_command_saves_and_config_shows_it_next_session(tmp_path):
    from test_workspace_cli import _out

    cfg = tmp_path / "cfg"
    out = _out(_repl(tmp_path, "/permissions\n/permissions yes\n/permissions local no", cfg))
    assert "not answered yet" in out and "auto_permissions" not in out.replace("Codex/Gemini auto-approval", "")
    assert (cfg / "config.toml").read_text().count("yes") == 1
    cfg_text = (cfg / "config.toml").read_text()
    assert 'auto_permissions = "yes"' in cfg_text and 'local_commands = "no"' in cfg_text
    out2 = _out(_repl(tmp_path, "/config", cfg))
    assert '"auto_permissions": "yes"' in out2 and '"local_commands": "no"' in out2


def test_bad_permissions_usage_changes_nothing(tmp_path):
    from test_workspace_cli import _out

    cfg = tmp_path / "cfg"
    out = _out(_repl(tmp_path, "/permissions maybe", cfg))
    assert "Usage: /permissions" in out and not (cfg / "config.toml").exists()


def test_non_interactive_build_without_an_answer_is_denied_with_a_note(tmp_path):
    from test_workspace_cli import _out

    cfg = tmp_path / "cfg"
    env = {"CLOGEM_AUTO_PERMISSIONS": ""}
    out = _out(_repl(tmp_path, "/build make a thing", cfg, **env))
    assert "CLOGEM_AUTO_PERMISSIONS=yes" in out
