"""One table of host packages per package manager, read by both the launcher and setup (#48, #49, #62)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from clogem.services import setup_wizard as w

TABLE = json.loads((Path(w.__file__).resolve().parents[1] / "data" / "host_tools.json").read_text())


def _which(*present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


def test_every_manager_covers_every_tool():
    for name, mgr in TABLE["managers"].items():
        assert set(mgr["packages"]) == {"python", "git", "curl", "node"}, name
        assert mgr["command"][0] == name or name == "brew", name
    assert TABLE["min_node"] == 20
    assert set(sum(TABLE["order"].values(), [])) == set(TABLE["managers"])


@pytest.mark.parametrize("manager", ["apt-get", "dnf", "zypper", "apk", "pacman"])
def test_linux_command_comes_from_the_table(manager):
    mgr = TABLE["managers"][manager]
    cmd = w.host_install_command("linux", ["git", "curl", "npm"], _which(manager, "sudo"), uid=1000)
    expected_pkgs = mgr["packages"]["git"] + mgr["packages"]["curl"] + mgr["packages"]["node"]
    assert cmd == ("sudo", *mgr["command"], *expected_pkgs)


def test_root_does_not_use_sudo():
    cmd = w.host_install_command("linux", ["git"], _which("apt-get"), uid=0)
    assert cmd == ("apt-get", "install", "-y", "git")


def test_non_root_without_sudo_gets_no_command_and_an_honest_hint():
    assert w.host_install_command("linux", ["git"], _which("apt-get"), uid=1000) is None
    hint = w.host_install_hint("linux", ["git"], which=_which("apt-get"), uid=1000)
    assert "sudo is not installed" in hint and "as root" in hint


def test_package_manager_priority_follows_the_table():
    cmd = w.host_install_command("linux", ["git"], _which("pacman", "apt-get", "sudo"), uid=1000)
    assert cmd[1] == "apt-get"
    assert w.host_install_command("linux", ["git"], _which("apk", "sudo"), uid=1000)[1] == "apk"


def test_no_known_manager_means_no_command():
    assert w.host_install_command("linux", ["git"], _which("sudo"), uid=1000) is None


def test_native_windows_is_not_supported():
    assert w.host_install_command("win32", ["git"], _which("winget")) is None
    assert "WSL" in w.host_install_hint("win32", ["git"])


@pytest.mark.parametrize("text,old", [("v18.19.1", True), ("v19.9.0", True), ("v20.0.0", False), ("v22.22.2", False), ("", False), ("junk", False)])
def test_old_node_is_detected(text, old):
    assert w.node_too_old(text) is old


def test_old_node_guidance_points_to_a_version_manager():
    text = w.node_guidance("v18.19.1")
    assert "20" in text and "nvm" in text and "NodeSource" in text and "v18.19.1" in text


def test_setup_warns_when_node_is_too_old(tmp_path):
    from clogem.services.doctor import DoctorContext, RunResult

    said = []
    w.run_setup(
        assume_yes=True, home=tmp_path, environ={"CLOGEM_CONFIG_DIR": str(tmp_path / "c"), "CLOGEM_HOME": str(tmp_path / "d")},
        which=lambda n: f"/bin/{n}", runner=lambda c: w.CmdResult(0), say=said.append, is_tty=False, platform="linux",
        node_version_fn=lambda: "v18.19.1",
        doctor_ctx=lambda env: DoctorContext(environ=dict(env), which=lambda n: None, run=lambda a, timeout=10.0: RunResult(1), offline=True),
    )
    assert any("older than Node 20" in s or "Node 20" in s for s in said) and any("nvm" in s for s in said)
