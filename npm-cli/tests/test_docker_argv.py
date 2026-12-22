from __future__ import annotations

import pytest

from clogem.safety.docker_validation import docker_run_argv


def _argv(**kw):
    base = dict(image="python:3.12-slim", tokens=["pytest", "-q"], sandbox_root="/tmp/sb", phase="run")
    base.update(kw)
    return docker_run_argv(**base)


def _flag_value(argv, flag):
    i = argv.index(flag)
    return argv[i + 1]


def test_run_phase_has_no_network_and_is_locked_down():
    a = _argv(uid_gid="1000:1000")
    assert a[:3] == ["docker", "run", "--rm"]
    assert _flag_value(a, "--network") == "none"
    assert _flag_value(a, "--user") == "1000:1000"
    assert _flag_value(a, "--cap-drop") == "ALL"
    assert _flag_value(a, "--security-opt") == "no-new-privileges"
    assert "--read-only" in a
    assert any(x.startswith("/tmp:") and "exec" in x for x in a if isinstance(x, str) and ":" in x)
    assert "HOME=/tmp" in a
    for flag in ("--memory", "--cpus", "--pids-limit"):
        assert _flag_value(a, flag)


def test_command_and_mount_come_last_and_unchanged():
    a = _argv()
    i = a.index("python:3.12-slim")
    assert a[i:] == ["python:3.12-slim", "pytest", "-q"]
    assert "/tmp/sb:/repo" in a and _flag_value(a, "-w") == "/repo"


def test_install_phase_keeps_network_and_root_but_is_limited():
    a = _argv(phase="install", tokens=["npm", "ci"], uid_gid="1000:1000")
    assert "--network" not in a
    assert "--user" not in a and "--read-only" not in a
    assert _flag_value(a, "--security-opt") == "no-new-privileges"
    for flag in ("--memory", "--cpus", "--pids-limit"):
        assert _flag_value(a, flag)


def test_network_opt_in_for_the_run_phase():
    a = _argv(network=True)
    assert "--network" not in a


def test_no_user_flag_when_uid_unknown():
    assert "--user" not in _argv(uid_gid=None)


def test_host_environment_is_never_forwarded():
    a = _argv()
    assert "-e" in a and all(a[i + 1] == "HOME=/tmp" for i, x in enumerate(a) if x == "-e")
    assert "--env-file" not in a


def test_unknown_phase_is_rejected():
    with pytest.raises(ValueError):
        _argv(phase="other")
