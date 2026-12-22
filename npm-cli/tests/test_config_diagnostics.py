from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from clogem.core.config_loader import diagnose_config_files, load_settings
from clogem.services.commands import handle_pre_pipeline_command
from test_commands_roles import _ctx, _FakeConsole


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("CLOGEM_VECTOR_RAG", raising=False)
    monkeypatch.delenv("CLOGEM_CONFIG_DIR", raising=False)  # use $HOME/.config like a real user
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)  # CI runners may set it
    return home


def _project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    p.mkdir()
    return p


def _user_cfg(home: Path) -> Path:
    d = home / ".config" / "clogem"
    d.mkdir(parents=True)
    return d / "config.toml"


def test_valid_file_has_no_problems_and_is_merged(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("build_timeout_sec = 77\n", encoding="utf-8")
    s, sources = load_settings(cwd=str(proj))
    assert s.build_timeout_sec == 77
    assert any(x.startswith("project:") for x in sources)
    assert diagnose_config_files(str(proj)) == []


def test_empty_file_is_not_a_problem(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("", encoding="utf-8")
    assert diagnose_config_files(str(proj)) == []


def test_missing_files_are_not_problems(tmp_path: Path) -> None:
    assert diagnose_config_files(str(_project(tmp_path))) == []


def test_malformed_toml_reported_without_contents_and_other_file_applied(
    tmp_path: Path, _isolated_home: Path
) -> None:
    proj = _project(tmp_path)
    user = _user_cfg(_isolated_home)
    user.write_text("build_timeout_sec = 55\n", encoding="utf-8")
    bad = proj / ".clogem.toml"
    bad.write_text('ok = 1\nsecret_token = "hunter2"\nbroken = = 3\n', encoding="utf-8")

    problems = diagnose_config_files(str(proj))
    assert len(problems) == 1
    line = problems[0]
    assert line.startswith("project: ")
    assert str(bad) in line
    assert "invalid TOML" in line
    assert "line 3" in line
    assert "hunter2" not in line

    s, sources = load_settings(cwd=str(proj))
    assert s.build_timeout_sec == 55
    assert any(x.startswith("user:") for x in sources)
    assert not any(x.startswith("project:") for x in sources)


def test_invalid_utf8_reported(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_bytes(b"\xff\xfe\x00bad")
    problems = diagnose_config_files(str(proj))
    assert len(problems) == 1
    assert "UTF-8" in problems[0]


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs POSIX permissions and a non-root user",
)
def test_unreadable_file_reported_and_skipped(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    cfg = proj / ".clogem.toml"
    cfg.write_text("build_timeout_sec = 12\n", encoding="utf-8")
    cfg.chmod(0)
    try:
        problems = diagnose_config_files(str(proj))
        _, sources = load_settings(cwd=str(proj))
    finally:
        cfg.chmod(0o600)
    assert len(problems) == 1
    assert "cannot read file (permission denied)" in problems[0]
    assert str(cfg) in problems[0]
    assert not any(x.startswith("project:") for x in sources)


def test_no_parser_available_reports_install_tomli(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("build_timeout_sec = 12\n", encoding="utf-8")
    problems = diagnose_config_files(str(proj))
    assert len(problems) == 1
    assert "TOML support unavailable: install tomli" in problems[0]
    _, sources = load_settings(cwd=str(proj))
    assert not any(x.startswith("project:") for x in sources)


def test_tomli_fallback_used_when_tomllib_missing(tmp_path: Path, monkeypatch) -> None:
    import types

    try:
        import tomllib as real
    except ImportError:  # Python 3.10: tomli is the real parser
        import tomli as real  # type: ignore[no-redef]

    calls: list[int] = []
    fake = types.ModuleType("tomli")

    def _loads(text: str):
        calls.append(1)
        return real.loads(text)

    fake.loads = _loads  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", fake)
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("build_timeout_sec = 41\n", encoding="utf-8")
    s, sources = load_settings(cwd=str(proj))
    assert calls
    assert s.build_timeout_sec == 41
    assert any(x.startswith("project:") for x in sources)
    assert diagnose_config_files(str(proj)) == []


def _run_config(monkeypatch, cwd: Path) -> str:
    class _Settings:
        def as_dict(self):
            return {"async_llm": True}

    monkeypatch.chdir(cwd)
    console = _FakeConsole()
    ctx = _ctx(console, {"coder": "codex"})
    ctx.settings = _Settings()
    handled, should_exit = handle_pre_pipeline_command("/config", ctx)
    assert handled is True and should_exit is False
    return "\n".join(console.lines)


def test_config_command_prints_problems_block(tmp_path: Path, monkeypatch) -> None:
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("x = = 1\n", encoding="utf-8")
    out = _run_config(monkeypatch, proj)
    assert "Config problems:" in out
    assert "invalid TOML" in out
    assert "async_llm" in out


def test_config_command_no_problems_block_when_clean(tmp_path: Path, monkeypatch) -> None:
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("build_timeout_sec = 5\n", encoding="utf-8")
    out = _run_config(monkeypatch, proj)
    assert "Config problems" not in out
    assert "async_llm" in out


def test_config_problem_lines_prefixed(tmp_path: Path) -> None:
    from clogem.core.config_loader import config_problem_lines

    proj = _project(tmp_path)
    assert config_problem_lines(str(proj)) == []
    (proj / ".clogem.toml").write_text("this is = = not toml\n", encoding="utf-8")
    lines = config_problem_lines(str(proj))
    assert len(lines) == 1
    assert lines[0].startswith("Config problem: project: ")
    assert "not toml" not in lines[0]


def test_cli_prints_config_problem_on_start(tmp_path: Path, _isolated_home: Path) -> None:
    from test_integration_cli import _run_cli, _write_fake_clis

    repo_root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    _write_fake_clis(bin_dir)
    proj = _project(tmp_path)
    (proj / ".clogem.toml").write_text("bad = = =\n", encoding="utf-8")
    home_env = {"HOME": str(_isolated_home), "USERPROFILE": str(_isolated_home)}
    proc = _run_cli(repo_root, "/exit\n", bin_dir, extra_env=home_env, cwd=proj)
    out = (proc.stdout or "") + (proc.stderr or "")
    assert out.count("Config problem: project:") == 1
    clean = _run_cli(repo_root, "/exit\n", bin_dir, extra_env=home_env)
    assert "Config problem" not in (clean.stdout or "") + (clean.stderr or "")
