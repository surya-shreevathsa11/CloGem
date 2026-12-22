from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from clogem.core.config import Settings, _as_bool, _as_choice, _as_int

_PROFILE_NAMES = ("default", "fast", "thorough")

# Maps TOML keys (snake_case) to Settings field names.
_TOML_FIELD_ALIASES: Dict[str, str] = {
    "codex_backend": "codex_backend",
    "gemini_backend": "gemini_backend",
    "subprocess_timeout_sec": "subprocess_timeout_sec",
    "build_timeout_sec": "build_timeout_sec",
    "pdf_timeout_sec": "pdf_timeout_sec",
    "validation_timeout_sec": "validation_timeout_sec",
    "validation_max_attempts": "validation_max_attempts",
    "validation_docker": "validation_docker",
    "vector_rag": "vector_rag",
    "log_dir": "log_dir",
    "profile": "profile",
    "plan_ttl_hours": "plan_ttl_hours",
    "auto_permissions": "auto_permissions",
    "local_commands": "local_commands",
    "debug": "debug",
}


def _toml_loads():
    """Return a TOML ``loads`` callable (tomllib, else tomli) or None."""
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


def _read_toml(path: Path) -> Tuple[Dict[str, Any], Optional[str]]:
    """Return (data, problem). problem is a short reason without file contents."""
    loads = _toml_loads()
    if loads is None:
        return {}, "TOML support unavailable: install tomli"
    try:
        raw = path.read_bytes()
    except PermissionError:
        return {}, "cannot read file (permission denied)"
    except OSError:
        return {}, "cannot read file"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {}, "file is not valid UTF-8"
    try:
        return loads(text), None
    except Exception as exc:
        m = re.search(r"line (\d+)", str(exc))
        return {}, f"invalid TOML at line {m.group(1)}" if m else "invalid TOML"


def _load_toml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data, _problem = _read_toml(path)
    return data


def diagnose_config_files(cwd: Optional[str] = None) -> List[str]:
    """One line per problem: "<label>: <path>: <reason>". Never includes file contents."""
    problems: List[str] = []
    for label, path in config_file_paths(cwd):
        _data, problem = _read_toml(path)
        if problem:
            problems.append(f"{label}: {path}: {problem}")
    return problems


def config_problem_lines(cwd: Optional[str] = None) -> List[str]:
    return [f"Config problem: {line}" for line in diagnose_config_files(cwd)]


def config_file_paths(cwd: Optional[str] = None) -> List[Tuple[str, Path]]:
    """Return (label, path) for config files in merge order."""
    base = Path(cwd or os.getcwd())
    from clogem.core.paths import config_dir

    home = config_dir() / "config.toml"
    local = base / ".clogem.toml"
    out: List[Tuple[str, Path]] = []
    if home.is_file():
        out.append(("user", home))
    if local.is_file():
        out.append(("project", local))
    return out


def _profile_section(data: Dict[str, Any], profile: str) -> Dict[str, Any]:
    profiles = data.get("profile")
    if not isinstance(profiles, dict):
        return {}
    section = profiles.get(profile)
    if isinstance(section, dict):
        return section
    return {}


def _merge_toml_into_settings(base: Settings, toml_data: Dict[str, Any], profile: str) -> Settings:
    """Apply [profile.X] and top-level keys onto a Settings copy via replace."""
    d = base.as_dict()
    top_profile = (toml_data.get("profile_name") or toml_data.get("active_profile") or profile)
    if isinstance(top_profile, str) and top_profile.strip():
        d["profile"] = top_profile.strip().lower()

    prof = _profile_section(toml_data, d.get("profile", "default"))
    for src in (prof, toml_data):
        if not isinstance(src, dict):
            continue
        for key, val in src.items():
            if key == "profile" or key.startswith("profile."):
                continue
            field = _TOML_FIELD_ALIASES.get(key, key)
            if field in d and val is not None:
                d[field] = val

    return Settings(**{k: d[k] for k in Settings.__dataclass_fields__})  # type: ignore[arg-type]


def vector_rag_available() -> bool:
    try:
        import lancedb  # noqa: F401

        return True
    except ImportError:
        return False


def resolve_vector_rag_from_env(explicit_env: Optional[str] = None) -> bool:
    """
    Smart default: on when lancedb is installed unless CLOGEM_VECTOR_RAG=0.
    Explicit env always wins.
    """
    if explicit_env is not None and explicit_env.strip():
        return _as_bool(explicit_env, False)
    if os.environ.get("CLOGEM_VECTOR_RAG") is not None:
        return _as_bool(os.environ.get("CLOGEM_VECTOR_RAG"), False)
    return vector_rag_available()


def apply_profile_preset(settings: Settings) -> Settings:
    """Apply fast/thorough presets on top of merged settings."""
    p = (settings.profile or "default").strip().lower()
    if p not in _PROFILE_NAMES or p == "default":
        return settings
    d = settings.as_dict()
    base_to = d.get("subprocess_timeout_sec", 60)
    if p == "fast":
        d["validation_max_attempts"] = min(d.get("validation_max_attempts", 2), 1)
        d["vector_rag"] = False
        d["build_timeout_sec"] = min(d.get("build_timeout_sec", base_to), 90)
    elif p == "thorough":
        d["validation_max_attempts"] = max(d.get("validation_max_attempts", 2), 3)
        d["validation_docker"] = True
        d["build_timeout_sec"] = max(d.get("build_timeout_sec", base_to), 300)
        d["pdf_timeout_sec"] = max(d.get("pdf_timeout_sec", 180), 300)
        d["validation_timeout_sec"] = max(d.get("validation_timeout_sec", base_to), 600)
        if vector_rag_available():
            d["vector_rag"] = True
    return Settings(**{k: d[k] for k in Settings.__dataclass_fields__})  # type: ignore[arg-type]


def load_settings(
    *,
    cwd: Optional[str] = None,
    cli_overrides: Optional[Dict[str, Any]] = None,
) -> Tuple[Settings, List[str]]:
    """
    Merge: defaults → TOML files → env → cli_overrides → profile preset.

    Returns (settings, list of loaded config source labels).
    """
    sources: List[str] = ["defaults"]
    s = Settings.from_env()
    # Re-resolve vector_rag with smart default when env unset
    env_rag = os.environ.get("CLOGEM_VECTOR_RAG")
    d = s.as_dict()
    d["vector_rag"] = resolve_vector_rag_from_env(env_rag)
    s = Settings(**{k: d[k] for k in Settings.__dataclass_fields__})  # type: ignore[arg-type]

    for label, path in config_file_paths(cwd):
        data, problem = _read_toml(path)
        if problem is None and data:
            s = _merge_toml_into_settings(s, data, s.profile)
            sources.append(f"{label}:{path}")

    s = apply_profile_preset(s)

    if cli_overrides:
        d = s.as_dict()
        for key, val in cli_overrides.items():
            if key in d and val is not None:
                d[key] = val
        s = Settings(**{k: d[k] for k in Settings.__dataclass_fields__})  # type: ignore[arg-type]
        sources.append("cli")

    return s, sources


_WRITABLE_KEYS = {"auto_permissions": {"yes", "no", "ask"}, "local_commands": {"yes", "no", "ask"}}


def set_user_config_value(key: str, value: str) -> Path:
    """Set one top-level string setting in the user's config.toml, keeping everything else as it is."""
    allowed = _WRITABLE_KEYS.get(key)
    if allowed is None:
        raise ValueError(f"{key} cannot be changed with this helper")
    if value not in allowed:
        raise ValueError(f"{key} must be one of: {', '.join(sorted(allowed))}")
    from clogem.core.paths import config_dir

    path = config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    new_line = f'{key} = "{value}"'
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    out: List[str] = []
    done = False
    for line in lines:
        if pattern.match(line):
            if not done:
                out.append(new_line)
                done = True
            continue
        out.append(line)
    if not done:
        # Top-level keys must come before the first [table], or they would belong to that table.
        at = next((i for i, ln in enumerate(out) if ln.lstrip().startswith("[")), len(out))
        out.insert(at, new_line)
        if at < len(out) - 1 and out[at + 1].strip():
            out.insert(at + 1, "")
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path
