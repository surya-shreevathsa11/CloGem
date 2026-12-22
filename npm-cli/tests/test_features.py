"""``clogem install vector|visual``: optional features go into the private venv, never the system Python (#66)."""
from __future__ import annotations

import json
import sys

import pytest

from clogem.services import features as f


class Runner:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, argv, log=None):
        self.calls.append(list(argv))
        if log is not None:
            log.write("$ " + " ".join(argv) + "\n")
        if self.fail_on and self.fail_on in " ".join(argv):
            return f.RunOutcome(1, "ERROR: no matching distribution")
        return f.RunOutcome(0, "ok")


def _run(tmp_path, name, *, remove=False, assume_yes=True, tty=True, answer="y", in_venv=True, runner=None, importable=True):
    said = []
    runner = runner or Runner()
    code = f.run_install(
        name, remove=remove, assume_yes=assume_yes, python="/venv/bin/python", in_venv=in_venv, tty=tty,
        state_dir=tmp_path / "state", runner=runner, ask=lambda q: answer, say=said.append,
        can_import=lambda mod: importable,
    )
    return code, said, runner


def test_vector_requirements_come_from_the_package_metadata_with_a_fallback():
    reqs = f.vector_requirements()
    names = {r.split(">")[0].split("=")[0].split("[")[0].strip().lower() for r in reqs}
    assert {"lancedb", "sentence-transformers", "numpy", "pyarrow"} <= names


def test_install_vector_uses_the_venv_python_with_pip_and_never_the_system(tmp_path):
    code, said, runner = _run(tmp_path, "vector")
    assert code == 0
    pip = runner.calls[0]
    assert pip[:4] == ["/venv/bin/python", "-m", "pip", "install"]
    assert any(a.startswith("lancedb") for a in pip)
    assert "pip" not in [c[0] for c in runner.calls]  # never a bare pip from PATH
    assert any("private environment" in s for s in said) and any("GB" in s for s in said)


def test_install_visual_installs_playwright_then_chromium(tmp_path):
    code, _said, runner = _run(tmp_path, "visual")
    assert code == 0
    assert runner.calls[0][:4] == ["/venv/bin/python", "-m", "pip", "install"] and "playwright" in runner.calls[0]
    assert runner.calls[1] == ["/venv/bin/python", "-m", "playwright", "install", "chromium"]


def test_remove_uninstalls_only_the_feature_packages(tmp_path):
    code, said, runner = _run(tmp_path, "vector", remove=True)
    assert code == 0
    assert runner.calls[0][:5] == ["/venv/bin/python", "-m", "pip", "uninstall", "-y"]
    assert "lancedb" in runner.calls[0] and "numpy" not in runner.calls[0]
    assert any("shared" in s.lower() for s in said)
    code, said, runner = _run(tmp_path, "visual", remove=True)
    assert runner.calls[0][-1] == "playwright" and any("ms-playwright" in s for s in said)


def test_refuses_outside_a_private_environment(tmp_path):
    code, said, runner = _run(tmp_path, "vector", in_venv=False)
    assert code == 2 and runner.calls == []
    assert any("not a private environment" in s for s in said)


def test_needs_consent_and_never_installs_without_a_yes(tmp_path):
    code, _s, runner = _run(tmp_path, "vector", assume_yes=False, answer="n")
    assert code == 1 and runner.calls == []
    code, said, runner = _run(tmp_path, "vector", assume_yes=False, tty=False)
    assert code == 2 and runner.calls == [] and any("--yes" in s for s in said)
    code, _s, runner = _run(tmp_path, "vector", assume_yes=False, answer="y")
    assert code == 0 and runner.calls


def test_unknown_feature_is_explained(tmp_path):
    code, said, runner = _run(tmp_path, "gpu")
    assert code == 2 and runner.calls == [] and any("vector" in s and "visual" in s for s in said)


def test_a_failed_install_records_nothing_and_points_to_the_log(tmp_path):
    code, said, runner = _run(tmp_path, "vector", runner=Runner(fail_on="lancedb"))
    assert code == 1
    assert not (tmp_path / "state" / "features.json").exists()
    log = tmp_path / "state" / "logs" / "feature-install.log"
    assert log.is_file() and "lancedb" in log.read_text()
    assert any(str(log) in s for s in said)


def test_success_is_recorded_and_removal_forgets_it(tmp_path):
    _run(tmp_path, "vector")
    assert json.loads((tmp_path / "state" / "features.json").read_text())["features"] == ["vector"]
    _run(tmp_path, "visual")
    _run(tmp_path, "vector", remove=True)
    assert json.loads((tmp_path / "state" / "features.json").read_text())["features"] == ["visual"]


def test_install_that_does_not_import_afterwards_is_reported(tmp_path):
    code, said, _r = _run(tmp_path, "vector", importable=False)
    assert code == 1 and any("could not be imported" in s for s in said)


def test_features_installed_for_an_earlier_version_are_listed(tmp_path):
    _run(tmp_path, "vector")
    assert f.recorded_features(tmp_path / "state") == ["vector"]
    assert f.missing_after_update(tmp_path / "state", can_import=lambda m: False) == ["vector"]
    assert f.missing_after_update(tmp_path / "state", can_import=lambda m: True) == []
