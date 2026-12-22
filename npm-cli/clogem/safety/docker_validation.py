from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Mapping, Optional


@dataclass(frozen=True)
class DockerInstallPlan:
    image_family: str | None
    commands: list[list[str]]


def normalize_repo_kind_for_docker(repo_kind: str) -> str:
    """
    Map detected repo kinds to Docker "families" used by the validator:
    - node-* => "node"
    - python-* => "python"
    """

    k = (repo_kind or "").strip()
    if k == "node" or k.startswith("node-"):
        return "node"
    if k == "python" or k.startswith("python-"):
        return "python"
    return k


def _has(signals: Mapping[str, bool], path: str) -> bool:
    return bool(signals.get(path))


def plan_docker_dependency_install(
    repo_kind: str, file_signals: Mapping[str, bool]
) -> DockerInstallPlan:
    """
    Plan best-effort dependency install commands inside the container.

    The caller is responsible for actually running these commands via Docker.
    """

    normalized = normalize_repo_kind_for_docker(repo_kind)
    commands: list[list[str]] = []

    if normalized == "node":
        if repo_kind == "node-npm" or repo_kind == "node":
            if _has(file_signals, "package-lock.json"):
                commands = [["npm", "ci"]]
            elif _has(file_signals, "package.json"):
                commands = [["npm", "install"]]
        elif repo_kind == "node-pnpm":
            if _has(file_signals, "package.json"):
                commands.append(["corepack", "enable"])
                if _has(file_signals, "pnpm-lock.yaml"):
                    commands.append(["pnpm", "install", "--frozen-lockfile"])
                else:
                    commands.append(["pnpm", "install"])
        elif repo_kind == "node-yarn":
            if _has(file_signals, "package.json"):
                commands.append(["corepack", "enable"])
                if _has(file_signals, "yarn.lock"):
                    commands.append(["yarn", "install", "--frozen-lockfile"])
                else:
                    commands.append(["yarn", "install"])
        else:
            commands = []

    elif normalized == "python":
        if repo_kind == "python":
            if _has(file_signals, "requirements.txt"):
                commands = [["pip", "install", "-r", "requirements.txt"]]
            elif _has(file_signals, "pyproject.toml") or _has(
                file_signals, "setup.py"
            ):
                commands = [["pip", "install", "."]]
        elif repo_kind == "python-poetry":
            if _has(file_signals, "poetry.lock"):
                commands = [
                    ["pip", "install", "poetry"],
                    ["poetry", "config", "virtualenvs.create", "false"],
                    ["poetry", "install"],
                ]
        elif repo_kind == "python-pdm":
                if _has(file_signals, "pdm.lock"):
                    commands = [["pip", "install", "pdm"], ["pdm", "install"]]
        else:
            commands = []
    else:
        commands = []

    if not commands:
        return DockerInstallPlan(image_family=normalized if normalized in ("node", "python") else None, commands=[])

    return DockerInstallPlan(image_family=normalized, commands=commands)


def _limit(env_name: str, default: str) -> str:
    return (os.environ.get(env_name) or "").strip() or default


def docker_run_argv(
    *,
    image: str,
    tokens: List[str],
    sandbox_root: str,
    phase: str = "run",
    uid_gid: Optional[str] = None,
    network: bool = False,
) -> List[str]:
    """Build the `docker run` command for one validation step.

    Two phases:
    - ``install``: dependency installation. Needs network and keeps the image's default
      user (it may install global tools), but gets no extra privileges and has resource limits.
    - ``run``: tests, lint and typecheck of code a model just wrote. No network (unless
      ``network=True``), the invoking user's uid/gid, no capabilities, a read-only root
      filesystem with a writable /tmp, and resource limits.

    The host environment is never forwarded: the only variable set is HOME=/tmp.
    """
    if phase not in ("install", "run"):
        raise ValueError(f"unknown docker phase: {phase!r}")
    argv: List[str] = [
        "docker",
        "run",
        "--rm",
        "--security-opt",
        "no-new-privileges",
        "--memory",
        _limit("CLOGEM_DOCKER_MEMORY", "2g"),
        "--cpus",
        _limit("CLOGEM_DOCKER_CPUS", "2"),
        "--pids-limit",
        _limit("CLOGEM_DOCKER_PIDS", "512"),
    ]
    if phase == "run":
        if not network:
            argv += ["--network", "none"]
        if uid_gid:
            argv += ["--user", uid_gid]
        argv += [
            "--cap-drop",
            "ALL",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,exec,nosuid,size=512m",
        ]
    argv += [
        "-e",
        "HOME=/tmp",
        "-v",
        f"{os.path.abspath(sandbox_root)}:/repo",
        "-w",
        "/repo",
        image,
        *tokens,
    ]
    return argv
