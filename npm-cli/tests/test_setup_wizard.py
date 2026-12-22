from __future__ import annotations

import sys
from pathlib import Path

from clogem.services.doctor import DoctorContext, RunResult
from clogem.services.setup_wizard import (
    CmdResult,
    clogem_data_dir,
    host_install_command,
    host_install_hint,
    missing_companions,
    parse_shell_block,
    render_shell_block,
    run_key,
    run_setup,
    upsert_shell_block,
)


def test_host_tools_use_homebrew_on_mac_and_apt_on_linux():
    mac = host_install_command(
        "darwin",
        ["git", "curl", "node"],
        lambda name: "/opt/homebrew/bin/brew" if name == "brew" else None,
    )
    assert mac == ("/opt/homebrew/bin/brew", "install", "git", "curl", "node")
    assert "apt" not in host_install_hint("darwin", ["git", "node"])

    linux = host_install_command(
        "linux",
        ["git", "curl", "npm"],
        lambda name: "/usr/bin/apt-get" if name == "apt-get" else None,
    )
    assert linux == (
        "sudo",
        "apt-get",
        "install",
        "-y",
        "git",
        "curl",
        "ca-certificates",
        "nodejs",
        "npm",
    )
    assert host_install_command("linux", [], lambda _name: "/usr/bin/apt-get") is None


def test_setup_installs_missing_host_tools_before_companions(tmp_path: Path):
    calls: list[tuple[str, ...]] = []

    def which(name: str):
        if name == "apt-get":
            return "/usr/bin/apt-get"
        if name in {"git", "curl", "node", "npm"}:
            return None
        return "/bin/" + name

    home = tmp_path / "home"
    home.mkdir()
    code = run_setup(
        assume_yes=True,
        home=home,
        environ={"SHELL": "/bin/zsh"},
        which=which,
        runner=lambda cmd: calls.append(tuple(cmd)) or CmdResult(0),
        is_tty=False,
        platform="linux",
        doctor_ctx=lambda env: DoctorContext(environ=dict(env), which=which, run=lambda a, timeout=10.0: RunResult(0, "1.0.0 --sandbox --approve-for-me --skip-git-repo-check --skip-trust --yolo"), offline=True),
    )
    assert code == 0
    assert calls == [("sudo", "apt-get", "install", "-y", "git", "curl", "ca-certificates", "nodejs", "npm")]


def test_missing_companions_reports_only_absent_tools():
    found = {"codex", "gemini"}
    missing = missing_companions(lambda name: "/bin/" + name if name in found else None)
    assert missing == ["claude", "grok"]


def test_shell_block_replaces_previous_settings_and_quotes_values():
    block = render_shell_block({"CLOGEM_GEMINI_BACKEND": "sdk", "GEMINI_API_KEY": "a b"})
    assert "export GEMINI_API_KEY='a b'" in block
    first = upsert_shell_block("export PATH=old\n", block)
    second = upsert_shell_block(first, render_shell_block({"CLOGEM_GEMINI_BACKEND": "cli"}))
    assert second.count("# >>> clogem setup >>>") == 1
    assert "export CLOGEM_GEMINI_BACKEND=cli" in second
    assert "sdk" not in second
    assert second.startswith("export PATH=old\n")


def test_key_command_rejects_an_unknown_provider(tmp_path: Path):
    notes: list[str] = []
    code = run_key(
        "nope",
        home=tmp_path,
        environ={"SHELL": "/bin/zsh"},
        say=notes.append,
        is_tty=True,
    )
    assert code == 2
    assert any("gemini" in note and "openai" in note for note in notes)


def test_render_and_parse_powershell_shell_block():
    block = render_shell_block(
        {
            "GEMINI_API_KEY": "value with spaces",
            "CLOGEM_GEMINI_BACKEND": "sdk",
        },
        powershell=True,
    )
    parsed = block.join(["prefix\n", "suffix\n"])
    values = parse_shell_block(parsed)
    assert values["GEMINI_API_KEY"] == "value with spaces"
    assert values["CLOGEM_GEMINI_BACKEND"] == "sdk"


def test_clogem_data_dir_follows_each_platform(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(sys, "platform", "linux")
    assert clogem_data_dir(home, {}) == home / ".local" / "share" / "clogem"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert clogem_data_dir(home, {}) == home / "Library" / "Application Support" / "clogem"
    monkeypatch.setattr(sys, "platform", "win32")
    assert clogem_data_dir(home, {}) == home / "AppData" / "Local" / "clogem"
    local = tmp_path / "local"
    assert clogem_data_dir(home, {"LOCALAPPDATA": str(local)}) == local / "clogem"
