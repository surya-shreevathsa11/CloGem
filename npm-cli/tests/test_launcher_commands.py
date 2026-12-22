"""The help lists every launcher command, from one shared table (#64)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
TABLE = json.loads((PKG / "clogem" / "data" / "launcher_commands.json").read_text())


def _help(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(PKG), CLOGEM_HOME=str(tmp_path / "d"), CLOGEM_CONFIG_DIR=str(tmp_path / "c"))
    return subprocess.run([sys.executable, "-m", "clogem.cli", "--help"], capture_output=True, text=True,
                          env=env, cwd=str(tmp_path), timeout=60, stdin=subprocess.DEVNULL).stdout


def test_python_help_lists_every_launcher_command_and_flag(tmp_path):
    text = _help(tmp_path)
    for cmd in TABLE["commands"]:
        assert cmd["usage"] in text, cmd["name"]
    for flag in TABLE["flags"]:
        assert flag["name"] in text, flag["name"]
    for must in ("update", "uninstall", "doctor", "--version", "--skip-setup", "install"):
        assert must in text


def test_table_has_a_usage_and_summary_for_each_entry():
    for entry in TABLE["commands"] + TABLE["flags"]:
        assert entry["summary"].strip()
    assert {c["name"] for c in TABLE["commands"]} >= {"update", "uninstall", "doctor", "install", "version", "setup", "key"}


def test_launcher_only_commands_explain_themselves_when_run_through_python_directly(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(PKG), CLOGEM_HOME=str(tmp_path / "d"), CLOGEM_CONFIG_DIR=str(tmp_path / "c"))
    for name in ("update", "uninstall"):
        proc = subprocess.run([sys.executable, "-m", "clogem.cli", name], capture_output=True, text=True, env=env,
                              cwd=str(tmp_path), timeout=60, stdin=subprocess.DEVNULL)
        assert proc.returncode == 2 and "npm launcher" in proc.stderr + proc.stdout, name
