"""Remembered trust decisions: which workspaces and which MCP plugins the user trusts.

Stored in the Clogem state folder (``trust.json``, mode 0600, versioned). Two
kinds of decision live here:

* a **workspace** is trusted so that Clogem may pass the provider CLIs their
  "trust this folder" flags for it, keyed by real path;
* an **MCP plugin** is trusted for one exact command, keyed by a hash of the
  command, arguments and declared environment, so a changed command must be
  trusted again.

Restricted folders are never trusted, and nothing here can lift that.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Any, Callable, Dict, Mapping, Optional

from clogem.core.logging_utils import get_logger

_log = get_logger(__name__)
_VERSION = 1


def _real(path: str) -> str:
    try:
        return os.path.realpath(path)
    except OSError:
        return os.path.abspath(path)


class TrustStore:
    def __init__(self, path: str) -> None:
        self.path = path

    # -- file handling ---------------------------------------------------
    def _load(self) -> Dict[str, Any]:
        empty: Dict[str, Any] = {"version": _VERSION, "workspaces": {}, "mcp": {}}
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return empty
        except (OSError, ValueError):
            return empty
        if not isinstance(data, dict):
            return empty
        data.setdefault("workspaces", {})
        data.setdefault("mcp", {})
        if not isinstance(data["workspaces"], dict) or not isinstance(data["mcp"], dict):
            return empty
        return data

    def _save(self, data: Dict[str, Any]) -> None:
        directory = os.path.dirname(self.path) or "."
        os.makedirs(directory, mode=0o700, exist_ok=True)
        # Keep an unreadable file instead of silently overwriting it.
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding="utf-8") as f:
                    json.load(f)
            except (OSError, ValueError):
                try:
                    os.replace(self.path, self.path + ".bak")
                except OSError:
                    pass
        data["version"] = _VERSION
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".trust-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- workspaces ------------------------------------------------------
    def is_workspace_trusted(self, root: str) -> bool:
        return _real(root) in self._load()["workspaces"]

    def trust_workspace(self, root: str) -> None:
        data = self._load()
        data["workspaces"][_real(root)] = {"trusted_at": int(time.time())}
        self._save(data)

    def revoke_workspace(self, root: str) -> None:
        data = self._load()
        if data["workspaces"].pop(_real(root), None) is not None:
            self._save(data)

    def workspaces(self) -> list:
        return sorted(self._load()["workspaces"])

    def mcp_names(self) -> list:
        return sorted(self._load()["mcp"])

    # -- MCP plugins -----------------------------------------------------
    def is_mcp_trusted(self, name: str, command_hash: str) -> bool:
        entry = self._load()["mcp"].get(name)
        return isinstance(entry, dict) and entry.get("hash") == command_hash

    def trust_mcp(self, name: str, command_hash: str) -> None:
        data = self._load()
        data["mcp"][name] = {"hash": command_hash, "trusted_at": int(time.time())}
        self._save(data)

    def revoke_mcp(self, name: str) -> None:
        data = self._load()
        if data["mcp"].pop(name, None) is not None:
            self._save(data)


def _truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def workspace_trust_decision(
    *,
    store: TrustStore,
    root: str,
    kind: str,
    env: Mapping[str, str],
    god_mode: bool,
    assume_yes: bool,
    interactive: bool,
    ask: Optional[Callable[[str], bool]],
) -> bool:
    """Decide whether the provider CLIs may be told to trust this workspace.

    * restricted folders: never;
    * a remembered decision: yes;
    * god mode, ``--yes`` or ``CLOGEM_TRUST_WORKSPACE=1``: yes for this session only (not saved);
    * an interactive terminal: ask once, and save a yes;
    * otherwise: no.
    """
    if kind == "restricted":
        return False
    if store.is_workspace_trusted(root):
        return True
    if god_mode or assume_yes or _truthy(env.get("CLOGEM_TRUST_WORKSPACE")):
        return True
    if interactive and ask is not None:
        if ask(root):
            store.trust_workspace(root)
            return True
    return False
