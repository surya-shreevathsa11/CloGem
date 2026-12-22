from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional, Protocol, Tuple


class ConsoleLike(Protocol):
    def print(self, *args: Any, **kwargs: Any) -> None: ...



@dataclass
class CommandContext:
    console: ConsoleLike
    Text: Callable[[str, Any], Any]
    MUTED: str
    TITLE: str
    LOG_WARN: str
    LOG_ERR: str
    LOG_OK: str
    section_rule: Callable[[str], None]
    models: Dict[str, Optional[str]]
    _codex_model: Optional[str]
    _gemini_model: Optional[str]
    _claude_model: Optional[str]
    _grok_model: Optional[str]
    role_provider_map: Dict[str, str]
    settings: Any
    _repo_root: Callable[[], str]
    _select_test_cmd: Callable[[], Optional[str]]
    _select_lint_cmd: Callable[[], Optional[str]]
    _run_local_command: Callable[..., Tuple[int, str, str]]
    _parse_github_repo_ref: Callable[[str], Tuple[str, str, str]]
    _github_repo_info: Callable[[str, str], str]
    ensure_run_permissions: Callable[[], None]
    run_permissions: Dict[str, Any]
    _run_with_ascii_progress: Callable[[str, Callable[[], Any]], Any]
    _run_proc: Callable[..., Any]
    _shlex_split_cmd: Callable[[str], Any]
    _mention_roots_list: Callable[[], Any]
    _resolve_mention_path: Callable[[str], Optional[str]]
    _path_allowed_for_mention: Callable[[str, Any], bool]
    _read_file_for_mention: Callable[[str], str]
    # Extended fields for async commands (optional for backwards compat)
    session: Any = None
    run_role: Optional[Callable[..., Awaitable[Tuple[str, str, int]]]] = None
    run_gemini: Optional[Callable[..., Awaitable[Tuple[str, str, int]]]] = None
    config_sources: Optional[Any] = None
    plan_ttl_hours: int = 48
    memory_handler: Optional[Callable[[str], bool]] = None
    permissions_handler: Optional[Callable[[str], bool]] = None
