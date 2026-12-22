"""One version everywhere, and a version report with the details people ask for (#71)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]


def _pyproject_version() -> str:
    text = (PKG / "pyproject.toml").read_text(encoding="utf-8")
    return re.search(r'(?m)^version\s*=\s*"([^"]+)"', text).group(1)


def test_package_json_and_pyproject_have_the_same_version():
    npm = json.loads((PKG / "package.json").read_text(encoding="utf-8"))["version"]
    assert _pyproject_version() == npm, "run scripts/set-version.py <version> to update both"


def test_set_version_script_updates_both_files_and_rejects_bad_input(tmp_path):
    for name in ("package.json", "pyproject.toml"):
        (tmp_path / name).write_text((PKG / name).read_text(encoding="utf-8"), encoding="utf-8")
    script = PKG / "scripts" / "set-version.py"
    ok = subprocess.run([sys.executable, str(script), "9.8.7", "--root", str(tmp_path)], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    assert json.loads((tmp_path / "package.json").read_text())["version"] == "9.8.7"
    assert re.search(r'(?m)^version = "9.8.7"$', (tmp_path / "pyproject.toml").read_text())
    for bad in ("v1", "1.2", "latest", "1.2.3; rm"):
        res = subprocess.run([sys.executable, str(script), bad, "--root", str(tmp_path)], capture_output=True, text=True)
        assert res.returncode != 0, bad
    assert json.loads((tmp_path / "package.json").read_text())["version"] == "9.8.7"  # unchanged by bad input


def test_version_report_has_cli_python_install_path_and_state_dir(tmp_path):
    from clogem.services.version_info import version_report

    lines = version_report(env={"CLOGEM_HOME": str(tmp_path / "d")}, installed_version="1.2.3")
    text = "\n".join(lines)
    assert lines[0] == "clogem 1.2.3"
    assert re.search(r"python \d+\.\d+\.\d+", text)
    assert "installed at" in text and str(Path(sys.modules["clogem"].__file__).parent) in text
    assert f"state: {tmp_path / 'd' / 'state'}" in text
    assert not (tmp_path / "d").exists(), "reporting must not create anything"


def _run(tmp_path, *args):
    env = dict(os.environ, PYTHONPATH=str(PKG), CLOGEM_HOME=str(tmp_path / "d"), CLOGEM_CONFIG_DIR=str(tmp_path / "c"))
    return subprocess.run([sys.executable, "-m", "clogem.cli", *args], capture_output=True, text=True,
                          env=env, cwd=str(tmp_path), timeout=60, stdin=subprocess.DEVNULL)


def test_flag_and_subcommand_print_the_same_report(tmp_path):
    flag = _run(tmp_path, "--version")
    sub = _run(tmp_path, "version")
    assert flag.returncode == 0 and sub.returncode == 0, flag.stderr + sub.stderr
    assert flag.stdout == sub.stdout
    first = flag.stdout.splitlines()[0]
    assert first == f"clogem {_pyproject_version()}" or first.startswith("clogem ")
    assert "state:" in flag.stdout and "python " in flag.stdout
    assert not (tmp_path / "d").exists()
