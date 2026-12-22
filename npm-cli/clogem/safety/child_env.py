"""Environments for the processes Clogem starts, with secrets removed.

Clogem loads provider API keys into its own environment. Every child process
inherits that environment unless it is replaced, so a test, a generated
script, a model-run shell command or a plugin could read (and send) keys it
has no need for. These helpers build a smaller environment for each kind of
child.

This is a scrub list, not an allowlist: an allowlist would break real
toolchains (nvm, virtualenvs, CI variables, proxies). Names that look like
secrets are removed; ``CLOGEM_PASS_ENV=NAME1,NAME2`` is the explicit opt-in
for local commands that really need one.
"""

from __future__ import annotations

import os
from typing import Dict, Iterable, Mapping, Optional, Set

_SECRET_SUFFIXES = (
    "_API_KEY",
    "_APIKEY",
    "_TOKEN",
    "_SECRET",
    "_PASSWORD",
    "_PASSWD",
    "_PRIVATE_KEY",
    "_ACCESS_KEY",
    "_SECRET_KEY",
    "_CREDENTIALS",
)
_SECRET_EXACT = {
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "API_KEY",
    "SSH_AUTH_SOCK",
    # May contain plugin tokens in its JSON.
    "CLOGEM_MCP_PLUGINS_JSON",
}
_SECRET_PREFIXES = ("AWS_", "AZURE_")
_SAFE_EXCEPTIONS = {"AWS_REGION", "AWS_DEFAULT_REGION", "AWS_PROFILE", "AWS_SDK_LOAD_CONFIG"}

# Credentials each provider CLI may keep.
PROVIDER_KEYS: Dict[str, Set[str]] = {
    "codex": {"OPENAI_API_KEY", "CODEX_API_KEY"},
    "gemini": {"GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS"},
    "grok": {"XAI_API_KEY"},
    "claude": {"ANTHROPIC_API_KEY"},
}

PASS_ENV_VAR = "CLOGEM_PASS_ENV"


def is_secret_env_name(name: str) -> bool:
    n = (name or "").upper()
    if not n or n in _SAFE_EXCEPTIONS:
        return False
    if n in _SECRET_EXACT:
        return True
    if n.startswith(_SECRET_PREFIXES):
        return True
    return n.endswith(_SECRET_SUFFIXES)


def _base(base: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if base is None else base


def _pass_names(base: Mapping[str, str]) -> Set[str]:
    raw = base.get(PASS_ENV_VAR, "") or ""
    return {part.strip() for part in raw.split(",") if part.strip()}


def _without_secrets(base: Mapping[str, str]) -> Dict[str, str]:
    return {k: v for k, v in base.items() if not is_secret_env_name(k)}


def scrubbed_env(base: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """A copy of the environment without secrets, plus names listed in CLOGEM_PASS_ENV."""
    src = _base(base)
    env = _without_secrets(src)
    for name in _pass_names(src):
        if name in src:
            env[name] = src[name]
    return env


def local_command_env(base: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """For /run, /test, /lint, validation, generated artifacts and git helpers."""
    return scrubbed_env(base)


def provider_env(provider: str, base: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """For a provider CLI: no secrets except that provider's own credentials."""
    src = _base(base)
    env = _without_secrets(src)
    for name in PROVIDER_KEYS.get((provider or "").lower(), set()):
        if name in src:
            env[name] = src[name]
    return env


def mcp_plugin_env(
    declared: Optional[Mapping[str, str]] = None,
    pass_names: Optional[Iterable[str]] = None,
    base: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """For an MCP plugin: no secrets except the variables declared for that plugin."""
    src = _base(base)
    env = _without_secrets(src)
    for name in pass_names or ():
        name = (name or "").strip()
        if name and name in src:
            env[name] = src[name]
    for key, value in (declared or {}).items():
        env[str(key)] = str(value)
    return env
