"""Paths that must never be indexed or sent to an embedding model.

Rules for ``is_sensitive_relpath`` (case-insensitive, ``/`` or ``\\`` separators):

* Any path with a component in ``SENSITIVE_DIR_NAMES`` (``.git``, ``.clogem``,
  ``.aws``, ``.ssh``, ``.gnupg``, ``.kube``, ``.terraform``) is sensitive.
* Basenames matched unconditionally: ``.env``, ``.env.*``, ``*.pem``, ``*.key``,
  ``*.p12``, ``*.pfx``, ``id_rsa*``, ``id_ed25519*``, ``id_ecdsa*``, ``*.kdbx``,
  ``.npmrc``, ``.pypirc``, ``.netrc``, ``*.tfstate``, ``*.tfstate.backup``.
* ``credentials*``, ``secrets*`` and ``service-account*`` match by basename
  prefix only for data-like files (no extension, or ``.json .yaml .yml .toml
  .txt .env .ini .cfg``). Source files such as ``secrets_helper.py`` or
  ``credentials_loader.py`` are NOT blocked.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath

SENSITIVE_DIR_NAMES = frozenset(
    {".git", ".clogem", ".aws", ".ssh", ".gnupg", ".kube", ".terraform"}
)

EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git", ".clogem", ".venv", "venv", "node_modules", "dist", "build",
        "__pycache__", ".tox", ".mypy_cache", ".ruff_cache", ".pytest_cache",
        ".idea", ".vscode", ".cursor-server", ".aws", ".ssh", ".gnupg",
        ".kube", ".terraform",
    }
)

_ALWAYS_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*",
    "id_ed25519*", "id_ecdsa*", "*.kdbx", ".npmrc", ".pypirc", ".netrc",
    "*.tfstate", "*.tfstate.backup",
)
_DATA_LIKE_PREFIXES = ("credentials", "secrets", "service-account")
_DATA_LIKE_EXTS = frozenset(
    {"", ".json", ".yaml", ".yml", ".toml", ".txt", ".env", ".ini", ".cfg"}
)


def is_sensitive_relpath(rel: str) -> bool:
    parts = [p for p in rel.replace("\\", "/").lower().split("/") if p and p != "."]
    if not parts:
        return False
    if any(p in SENSITIVE_DIR_NAMES for p in parts[:-1]):
        return True
    name = parts[-1]
    if any(fnmatch.fnmatchcase(name, pat) for pat in _ALWAYS_PATTERNS):
        return True
    if name.startswith(_DATA_LIKE_PREFIXES):
        ext = posixpath.splitext(name)[1]
        return ext in _DATA_LIKE_EXTS
    return False


def is_within_repo(path: str, repo_root: str) -> bool:
    """True when ``path`` resolves (symlinks followed) to a location inside ``repo_root``."""
    try:
        root = os.path.realpath(repo_root)
        target = os.path.realpath(path)
        return os.path.commonpath([root, target]) == root
    except (OSError, ValueError):
        return False


def is_safe_source_file(path: str, repo_root: str) -> bool:
    """True when ``path`` may be read as repo source.

    Any symlinked file is rejected (even one that stays inside the repo), and
    the real path must resolve inside ``repo_root``, so a symlinked parent
    directory pointing outside is rejected too.
    """
    try:
        if os.path.islink(path):
            return False
    except OSError:
        return False
    return is_within_repo(path, repo_root)
