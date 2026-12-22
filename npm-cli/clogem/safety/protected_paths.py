"""Path normalization and the protected-path policy for model-generated writes."""
from __future__ import annotations

import json
import re
from typing import Any, Optional, Tuple

from clogem.context.sensitive_paths import is_sensitive_relpath

_DRIVE_RE = re.compile(r"^[A-Za-z]:")

ABSOLUTE_MARKER = "absolute"

_PROTECTED_DIRS = {
    ".git": "git hooks and settings",
    ".github": "CI workflow",
    ".circleci": "CI workflow",
    ".husky": "git hooks and settings",
    ".githooks": "git hooks and settings",
    ".clogem": "clogem settings",
    ".ssh": "credentials",
    ".aws": "credentials",
    ".gnupg": "credentials",
    ".kube": "credentials",
    ".terraform": "infrastructure state",
}
_CI_FILES = {".gitlab-ci.yml", "jenkinsfile", "azure-pipelines.yml"}
_CRED_FILES = {".npmrc", ".pypirc", ".netrc"}
_SHELL_FILES = {".bashrc", ".bash_profile", ".profile", ".zshrc", ".zprofile", ".zshenv", ".zlogin"}
_LOCKFILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "pipfile.lock",
    "cargo.lock",
    "uv.lock",
    "composer.lock",
    "gemfile.lock",
}
_PACKAGE_JSON_KEYS = ("scripts", "bin", "husky", "lint-staged", "simple-git-hooks")
_PYPROJECT_KEYS = (
    ("build-system",),
    ("project", "scripts"),
    ("project", "gui-scripts"),
    ("project", "entry-points"),
    ("tool", "poetry", "scripts"),
)
_UNVERIFIED = "could not verify"


def normalize_model_path(raw: str) -> Tuple[Optional[str], str]:
    """Normalize a model-supplied path.

    Returns ``(path, reason)``. On rejection ``path`` is None and ``reason`` says why.
    A relative result is POSIX-style with no leading ``./`` and ``reason == ""``.
    An absolute POSIX path is returned normalized (still absolute) with
    ``reason == "absolute"``; the planner must check it against the workspace.
    """
    s = (raw or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'`":
        s = s[1:-1].strip()
    if not s:
        return None, "empty file name"
    if "\x00" in s:
        return None, "NUL byte in path"
    s = s.replace("\\", "/")
    if _DRIVE_RE.match(s):
        return None, "drive-letter path not allowed"
    if s.startswith("//"):
        return None, "UNC/device path not allowed"
    if s.endswith("/"):
        return None, "directory path not allowed"
    absolute = s.startswith("/")
    stack: list[str] = []
    for seg in s.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if not stack:
                return None, "path escapes the workspace"
            stack.pop()
            continue
        stack.append(seg)
    if not stack:
        return None, "empty file name"
    joined = "/".join(stack)
    if absolute:
        return "/" + joined, ABSOLUTE_MARKER
    return joined, ""


def _toml_loads():
    try:
        import tomllib

        return tomllib.loads
    except ImportError:
        pass
    try:
        import tomli

        return tomli.loads
    except ImportError:
        return None


def _dig(data: Any, path: Tuple[str, ...]) -> Any:
    cur = data
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _package_json_reason(old_text, new_text, is_new) -> Optional[str]:
    if new_text is None or (old_text is None and not is_new):
        return _UNVERIFIED
    try:
        new = json.loads(new_text)
        old = {} if is_new and old_text is None else json.loads(old_text)
    except (ValueError, TypeError):
        return _UNVERIFIED
    if not isinstance(new, dict) or not isinstance(old, dict):
        return _UNVERIFIED
    if any(old.get(k) != new.get(k) for k in _PACKAGE_JSON_KEYS):
        return "can run code on install"
    return None


def _pyproject_reason(old_text, new_text, is_new) -> Optional[str]:
    loads = _toml_loads()
    if loads is None or new_text is None or (old_text is None and not is_new):
        return _UNVERIFIED
    try:
        new = loads(new_text)
        old = {} if is_new and old_text is None else loads(old_text)
    except Exception:
        return _UNVERIFIED
    if any(_dig(old, p) != _dig(new, p) for p in _PYPROJECT_KEYS):
        return "can run code on install"
    return None


def protected_reason(
    rel: str,
    *,
    old_text: Optional[str] = None,
    new_text: Optional[str] = None,
    is_new: bool = False,
) -> Optional[str]:
    """Short reason when writing ``rel`` needs explicit approval, else None."""
    parts = [p for p in rel.replace("\\", "/").casefold().split("/") if p and p != "."]
    if not parts:
        return None
    for p in parts:
        if p in _PROTECTED_DIRS:
            return _PROTECTED_DIRS[p]
    name = parts[-1]
    if name in _CI_FILES:
        return "CI workflow"
    if name in _CRED_FILES or name.startswith(".env"):
        return "credentials"
    if name in _SHELL_FILES:
        return "shell startup file"
    if name in _LOCKFILES:
        return "lockfile"
    if name == "setup.py":
        return "can run code on install"
    if is_sensitive_relpath(rel):
        return "sensitive file"
    if name == "package.json":
        return _package_json_reason(old_text, new_text, is_new)
    if name == "pyproject.toml":
        return _pyproject_reason(old_text, new_text, is_new)
    return None


__all__ = ["ABSOLUTE_MARKER", "normalize_model_path", "protected_reason"]
