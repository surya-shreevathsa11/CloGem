#!/usr/bin/env python3
from dataclasses import dataclass
from typing import List

from clogem.integrations import artifacts as artifact_helpers
from clogem.core.config import Settings
from clogem.core.logging_utils import get_logger
from clogem.providers import prompts as prompt_defs
from clogem.state.memory import MemoryStore
from clogem.ui import (
    ACTIVITY_ACCENT,
    ACTIVITY_BAD,
    ACTIVITY_DIM,
    ACTIVITY_FRAMES,
    ACTIVITY_INK,
    ACTIVITY_RESET,
    boot_sequence,
    input_outline,
)

logger = get_logger(__name__)


@dataclass
class SubTask:
    id: str
    description: str
    target_files: List[str]
    status: str


async def async_main():
    import asyncio
    import contextvars
    import argparse
    import json
    import subprocess
    import re
    import os
    import sys
    import time
    import webbrowser
    import shutil
    import urllib.parse
    import urllib.request
    import urllib.error
    from pathlib import Path
    from datetime import datetime, timezone
    from typing import Dict, List, Optional, Set, Tuple

    import threading

    from rich.console import Console
    from rich.rule import Rule
    from rich.text import Text

    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import Completer
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.history import InMemoryHistory
        from prompt_toolkit.output.color_depth import ColorDepth
        from prompt_toolkit.shortcuts import CompleteStyle
        from prompt_toolkit.styles import Style
    except ImportError:
        PromptSession = None
        Completer = None  # type: ignore
        KeyBindings = None  # type: ignore
        CompleteStyle = None  # type: ignore
        InMemoryHistory = None  # type: ignore
        Style = None  # type: ignore
        ColorDepth = None  # type: ignore

    from clogem.state.session_journal import SessionJournal
    from clogem.services.pdf_pipeline import PdfPipelineDeps, run_pdf_generation_pipeline, wants_pdf_handling
    from clogem.safety.command_policy import ALLOWED_EXECUTABLES, validate_local_command_args
    from clogem.providers.llm_clients import (
        claude_generate,
        claude_generate_async,
        claude_stream_async,
        gemini_generate,
        gemini_generate_async,
        gemini_stream_async,
        gemini_generate_with_google_search,
        gemini_generate_with_google_search_async,
        gemini_generate_with_image,
        gemini_generate_with_image_async,
        openai_generate,
        openai_generate_async,
        openai_stream_async,
        grok_generate,
        grok_stream_async,
    )
    from clogem.providers.role_mapping import (
        explicit_role_names,
        fallback_default_grok,
        grok_provider_available,
        needed_providers,
        resolve_role_provider_map,
    )
    from clogem.services.commands import handle_pre_pipeline_command
    from clogem.services.contracts import CommandContext
    from clogem.services.pipeline import build_context_blocks, frontend_context_for_task
    from clogem.services.realtime_intent import (
        build_realtime_gemini_prompt,
        local_datetime_context_block,
        needs_realtime_web_assist,
    )
    from clogem.services.research import conduct_multi_model_research, research_providers
    from clogem.services.routing import parse_session_directive
    from clogem.integrations.visual_review import capture_frontend_screenshot

    class _VersionAction(argparse.Action):
        def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help=None):
            super().__init__(option_strings=option_strings, dest=dest, default=default, nargs=0, help=help)

        def __call__(self, parser, namespace, values, option_string=None):
            from clogem.services.version_info import version_report

            print("\n".join(version_report()))
            parser.exit()

    def _launcher_commands_help() -> str:
        """The commands and flags the npm launcher handles, from the table the launcher also reads."""
        import json as _json

        try:
            table = _json.loads(
                (Path(__file__).resolve().parent / "data" / "launcher_commands.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return ""
        lines = ["Commands:"]
        for item in table.get("commands", []):
            lines.append(f"  {item['usage']}")
            lines.append(f"      {item['summary']}")
        lines.append("")
        lines.append("Flags:")
        for item in table.get("flags", []):
            lines.append(f"  {item['name']}")
            lines.append(f"      {item['summary']}")
        return "\n".join(lines) + "\n\n"

    _ap = argparse.ArgumentParser(
        prog="clogem",
        description="Clogem: Codex + Gemini dual-agent loop (generate, review, improve).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            _launcher_commands_help()
            + "LLM models are chosen separately for Codex (draft/improve) and Gemini (review/summary).\n"
            "Omit both flags to let each CLI use its default model (no -m passed).\n"
            "\n"
            "Examples:\n"
            "  clogem\n"
            "  clogem --codex-model o3 --gemini-model gemini-2.5-pro\n"
            "  clogem --role-provider coder=claude --claude-model claude-sonnet-4-6\n"
            "  clogem --role-provider coder=grok\n"
            "\n"
            "Env (when flags omitted): CLOGEM_CODEX_MODEL, CLOGEM_GEMINI_MODEL, CLOGEM_CLAUDE_MODEL, CLOGEM_GROK_MODEL\n"
            "Valid IDs depend on your codex/gemini/grok CLI and account; see `codex exec --help`, `gemini --help`, and `grok --help`."
        ),
    )
    _ap.add_argument(
        "--codex-model",
        metavar="MODEL_ID",
        default=None,
        help=(
            "LLM for Codex (generate + improve steps). Passed as `codex exec -m MODEL_ID`. "
            "Omit to use the Codex CLI default."
        ),
    )
    _ap.add_argument(
        "--gemini-model",
        metavar="MODEL_ID",
        default=None,
        help=(
            "LLM for Gemini (review + summary steps). Passed as `gemini -m MODEL_ID`. "
            "Omit to use the Gemini CLI default."
        ),
    )
    _ap.add_argument(
        "--claude-model",
        metavar="MODEL_ID",
        default=None,
        help=(
            "LLM for Claude SDK calls. Omit to use CLOGEM_CLAUDE_MODEL/CLOGEM_CLAUDE_SDK_MODEL "
            "or the built-in default."
        ),
    )
    _ap.add_argument(
        "--grok-model",
        metavar="MODEL_ID",
        default=None,
        help=(
            "LLM for Grok. Passed as `grok -m MODEL_ID` on the CLI path, or used as the "
            "xAI API model on the SDK path. Omit to use the CLI default or grok-4.7 on SDK."
        ),
    )
    _ap.add_argument(
        "--role-provider",
        metavar="ROLE=PROVIDER",
        action="append",
        default=[],
        help=(
            "Map a role to a provider; repeatable. Roles: orchestrator, planner, coder, reviewer, summariser. "
            "Providers: codex, gemini, claude, grok."
        ),
    )
    _ap.add_argument(
        "--validation-docker",
        action="store_true",
        help=(
            "Prefer Docker-based validation (tests/lint/typecheck) when available, "
            "fallback to the tempfile filesystem sandbox otherwise."
        ),
    )
    _ap.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose (INFO) logging to stderr.",
    )
    _ap.add_argument(
        "--god-mode",
        action="store_true",
        help=(
            "Auto-grant permissions: Codex uses workspace write with automatic approval, "
            "Gemini uses --yolo, and local commands run without prompting. "
            "Equivalent to CLOGEM_GOD_MODE=1."
        ),
    )
    _ap.add_argument(
        "--workspace",
        metavar="PATH",
        default=None,
        help="Project folder to use instead of the current directory (or set CLOGEM_WORKSPACE).",
    )

    _ap.add_argument(
        "--version", action=_VersionAction,
        help="Print the version, Python version, install path and state folder, then exit.",
    )

    _ap.add_argument(
        "--skip-setup", action="store_true",
        help="Skip the first-run setup wizard (handled by the npm launcher).",
    )

    _subparsers = _ap.add_subparsers(dest="subcommand")
    _run_sp = _subparsers.add_parser(
        "run",
        help="Execute a single non-interactive task and exit.",
    )
    _run_sp.add_argument("task", nargs="?", default=None, help="Task text to execute.")
    _run_sp.add_argument("--task-file", metavar="PATH", default=None, help="Read task from file.")
    _run_sp.add_argument("--issue", type=int, default=None, metavar="N", help="Link to GitHub issue N.")
    _run_sp.add_argument("--yes", action="store_true", help="Skip confirmation prompts.")
    _run_sp.add_argument("--json-trace", action="store_true", help="Print trace path on completion.")
    _subparsers.add_parser(
        "resume",
        help="Pick a previous session to continue from (interactive session picker).",
    )
    _setup_sp = _subparsers.add_parser(
        "setup",
        help="Install provider CLIs, save API keys privately and check that each provider works.",
    )
    _setup_sp.add_argument(
        "--yes",
        action="store_true",
        help="Full setup without prompting. Keys come from the environment or --key-file.",
    )
    _setup_sp.add_argument(
        "--key-file",
        metavar="PATH",
        default=None,
        help="Read NAME=value API keys from PATH (use - for standard input) instead of prompting.",
    )
    _setup_sp.add_argument(
        "--shell-rc",
        action="store_true",
        help="Also export the saved keys from your shell startup file (off by default).",
    )
    _key_sp = _subparsers.add_parser(
        "key",
        help="Add or replace one provider API key without reinstalling tools.",
    )
    _key_sp.add_argument(
        "name",
        nargs="?",
        default=None,
        help="gemini, claude, grok, or openai. Omit to list which keys are saved.",
    )

    _install_sp = _subparsers.add_parser(
        "install",
        help="Add or remove vector search or visual review in Clogem's private environment.",
    )
    _install_sp.add_argument("feature", help="vector or visual")
    _install_sp.add_argument("--remove", action="store_true", help="Remove the feature instead of installing it.")
    _install_sp.add_argument("--yes", action="store_true", help="Do not ask for confirmation.")
    for _launcher_only in ("update", "uninstall"):
        _subparsers.add_parser(_launcher_only, help="Handled by the npm launcher (run it as: clogem " + _launcher_only + ").")
    _subparsers.add_parser(
        "version",
        help="Print the version, Python version, install path and state folder.",
    )
    _doctor_sp = _subparsers.add_parser(
        "doctor",
        help="Check what works and what does not, with the exact fix for each problem.",
    )
    _doctor_sp.add_argument("--json", action="store_true", help="Print the report as JSON.")
    _doctor_sp.add_argument(
        "--fix", action="store_true", help="Apply safe fixes (tighten key file permissions)."
    )
    _doctor_sp.add_argument(
        "--offline", action="store_true", help="Do not call provider APIs to verify keys."
    )

    _cache_sp = _subparsers.add_parser(
        "cache",
        help="Show or clear Clogem's stored data (indexes, logs, history, memory).",
    )
    _cache_sub = _cache_sp.add_subparsers(dest="cache_action")
    _cache_sub.required = True
    _cache_sub.add_parser("status", help="List each store with its size and location.")
    _cache_clear_sp = _cache_sub.add_parser("clear", help="Delete one or more stores.")
    _cache_clear_sp.add_argument(
        "targets",
        nargs="+",
        metavar="TARGET",
        help="vector, symbols, logs, history, memory, model, or all (vector+symbols+logs).",
    )
    _cache_clear_sp.add_argument("--yes", action="store_true", help="Do not ask for confirmation.")
    _cache_clear_sp.add_argument(
        "--all-repos", action="store_true", help="Apply vector/symbols to every repository."
    )

    _args = _ap.parse_args()
    if getattr(_args, "subcommand", None) == "cache":
        from clogem.state.cache_admin import run_cache

        raise SystemExit(
            run_cache(
                _args.cache_action,
                getattr(_args, "targets", []),
                assume_yes=bool(getattr(_args, "yes", False)),
                all_repos=bool(getattr(_args, "all_repos", False)),
            )
        )
    if getattr(_args, "subcommand", None) in ("update", "uninstall"):
        sys.stderr.write(
            f"clogem {_args.subcommand} is handled by the npm launcher. Run it with the clogem command from "
            "your npm install (npm install -g @shywolf/clogem), not with python -m clogem.cli.\n"
        )
        raise SystemExit(2)
    if getattr(_args, "subcommand", None) == "install":
        from clogem.services.features import run_install

        raise SystemExit(
            run_install(
                _args.feature, remove=bool(_args.remove), assume_yes=bool(_args.yes)
            )
        )
    if getattr(_args, "subcommand", None) == "version":
        from clogem.services.version_info import version_report

        print("\n".join(version_report()))
        raise SystemExit(0)
    if getattr(_args, "subcommand", None) == "doctor":
        from clogem.services.doctor import run_doctor_command

        raise SystemExit(
            run_doctor_command(
                as_json=bool(getattr(_args, "json", False)),
                fix=bool(getattr(_args, "fix", False)),
                offline=bool(getattr(_args, "offline", False)),
                role_cli=list(_args.role_provider or []),
            )
        )
    if getattr(_args, "subcommand", None) in ("setup", "key"):
        # These commands are plain blocking prompts. Inside asyncio.run the first Ctrl-C only
        # schedules a task cancel, which a blocked input() never sees, so restore the normal handler.
        import signal as _signal

        _signal.signal(_signal.SIGINT, _signal.default_int_handler)
    if getattr(_args, "subcommand", None) == "setup":
        from clogem.services.setup_wizard import run_setup

        raise SystemExit(
            run_setup(
                assume_yes=bool(getattr(_args, "yes", False)),
                key_file=getattr(_args, "key_file", None),
                shell_rc=bool(getattr(_args, "shell_rc", False)),
            )
        )
    if getattr(_args, "subcommand", None) == "key":
        from clogem.services.setup_wizard import run_key

        raise SystemExit(run_key(getattr(_args, "name", None)))
    _codex_model = (_args.codex_model or os.environ.get("CLOGEM_CODEX_MODEL") or "").strip() or None
    _gemini_model = (_args.gemini_model or os.environ.get("CLOGEM_GEMINI_MODEL") or "").strip() or None
    _claude_model = (_args.claude_model or os.environ.get("CLOGEM_CLAUDE_MODEL") or "").strip() or None
    _grok_model = (_args.grok_model or os.environ.get("CLOGEM_GROK_MODEL") or "").strip() or None

    from clogem.core.config_loader import load_settings as _load_settings
    _cli_overrides: dict = {}
    if getattr(_args, "validation_docker", False):
        _cli_overrides["validation_docker"] = True
    if getattr(_args, "verbose", False):
        _cli_overrides["debug"] = True
    if getattr(_args, "god_mode", False):
        _cli_overrides["god_mode"] = True
    settings, config_sources = _load_settings(cwd=os.getcwd(), cli_overrides=_cli_overrides or None)

    loop = asyncio.get_running_loop()

    def _loop_exception_handler(_loop, context) -> None:
        exc = context.get("exception")
        msg = str(context.get("message") or "")
        from clogem.ui import is_genai_cleanup_noise

        # prompt_toolkit prints this as "Press ENTER to continue" unless we swallow it.
        if is_genai_cleanup_noise(msg, exc if isinstance(exc, BaseException) else None):
            logger.debug(
                "Suppressed google-genai async cleanup exception noise",
                exc_info=True,
            )
            return
        _loop.default_exception_handler(context)

    loop.set_exception_handler(_loop_exception_handler)

    _role_env = os.environ.get("CLOGEM_ROLE_PROVIDER_MAP", "")
    _role_cli = list(_args.role_provider or [])
    role_provider_map = resolve_role_provider_map(
        env_map_raw=_role_env,
        cli_pairs=_role_cli,
    )
    if not grok_provider_available():
        _before = dict(role_provider_map)
        role_provider_map = fallback_default_grok(
            role_provider_map,
            explicit_role_names(env_map_raw=_role_env, cli_pairs=_role_cli),
        )
        if role_provider_map != _before:
            sys.stdout.write(
                "clogem: Grok is not available, so planner uses Codex. "
                "Install the grok CLI or set XAI_API_KEY to plan with Grok.\n"
            )
            sys.stdout.flush()
    validation_docker_requested = bool(_args.validation_docker) or settings.validation_docker
    require_docker_for_validation = settings.strict_sandbox

    if not await asyncio.to_thread(boot_sequence, needed_providers(role_provider_map)):
        raise SystemExit(1)

    # Configure verbose logging if requested
    if settings.debug or getattr(_args, "verbose", False):
        from clogem.core.logging_utils import apply_verbose_logging

        apply_verbose_logging()

    # Warm ink on a dark terminal. One accent, no hot pink.
    BORDER = "#3c3834"
    TITLE = "#ece8e3"
    SUBTITLE = "#9a948c"
    MUTED = "#9a948c"
    DIM = "dim"
    ITALIC_DIM = "italic #8a847c"
    LOG_START = "#c47a6e"
    LOG_DONE = "#b7c0b4"
    LOG_WARN = "#c4ae86"
    LOG_ERR = "#d08078"
    LOG_OK = "#b7c0b4"
    LOG_TRACE = "italic #8a847c"

    console = Console()

    from clogem.core.config_loader import config_problem_lines as _config_problem_lines

    for _problem in _config_problem_lines(os.getcwd()):
        console.print(Text(_problem, style=LOG_WARN))

    from clogem.safety.workspace import resolve_workspace as _resolve_workspace
    from clogem.context.untrusted import wrap_untrusted
    from clogem.core.redact import redact_text, redact_with_count
    from clogem.safety.child_env import local_command_env, provider_env

    try:
        workspace = _resolve_workspace(
            os.getcwd(), explicit=getattr(_args, "workspace", None) or None
        )
    except ValueError as _ws_err:
        console.print(Text(str(_ws_err), style=LOG_ERR))
        raise SystemExit(2)
    console.print(
        Text(workspace.describe(), style=LOG_WARN if workspace.kind == "restricted" else MUTED),
        soft_wrap=True,
    )
    workspace_restricted = workspace.kind == "restricted"
    write_approval_state: dict = {}

    from clogem.state import disclosure as _disclosure
    from clogem.core.paths import state_dir as _disclosure_state_dir

    _disclosure_dir = str(_disclosure_state_dir())
    if _disclosure.should_show(_disclosure_dir):
        console.print(Text(_disclosure.DISCLOSURE_TEXT, style=MUTED), soft_wrap=True)
        _disclosure.mark_shown(_disclosure_dir)

    # One line, at most once a day, and only on a terminal. It comes from a cache, so it never waits for the network.
    try:
        from clogem.services.update_check import check as _update_check
        from clogem.services.version_info import installed_version as _installed_version

        _update_line = _update_check(
            state_dir=Path(_disclosure_dir),
            current=_installed_version(),
            tty=sys.stdout.isatty() and sys.stdin.isatty(),
            env=os.environ,
        )
        if _update_line:
            console.print(Text(_update_line, style=MUTED), soft_wrap=True)
    except Exception:  # noqa: BLE001 - a notice must never stop a session from starting
        logger.debug("update check skipped", exc_info=True)

    if settings.god_mode:
        console.print()
        console.print(Text("  god mode", style="#c47a6e"), end="")
        console.print(Text("  ·  approvals are already on", style="#9a948c"))
        console.print()

    # --- Session state (shared across turns) ---
    from clogem.runtime.session import SessionState
    session = SessionState()
    if getattr(_args, "subcommand", None) == "run":
        session.run_auto_yes = getattr(_args, "yes", False)
        session.linked_issue = getattr(_args, "issue", None)

    # Best-effort token totals per provider (parsed from CLI output when present).
    session_tokens = {"codex": 0, "gemini": 0, "claude": 0, "grok": 0}
    # None = not asked yet; True/False = user chose automatic Codex approval and Gemini --yolo.
    auto_permissions: dict = {"granted": True if settings.god_mode else None}
    # None = not asked yet; True/False = user chose whether clogem can execute local shell commands (/run, /test, /lint, /github/clone).
    run_permissions: dict = {"granted": True if settings.god_mode else None}

    if settings.god_mode:
        session.run_auto_yes = True
    # Effective LLM IDs for this process (separate per backend); from CLI/env, change with /codex/model and /gemini/model.
    models: dict = {"codex": _codex_model, "gemini": _gemini_model, "claude": _claude_model, "grok": _grok_model}

    def _llm_status_line(human: str, cli_hint: str, model_id: Optional[str]) -> str:
        """human = short label; cli_hint = codex|gemini for messages."""
        if model_id:
            return f"{human}: {model_id}"
        return (
            f"{human}: default (clogem does not pass -m; `{cli_hint}` CLI default model)"
        )

    ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    AI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai")
    from clogem.core.paths import ensure_private_dir, state_dir as _state_dir
    from clogem.state.state_migration import migrate_legacy_state

    _state = _state_dir()
    ensure_private_dir(_state)
    _legacy_dir = os.environ.get("CLOGEM_LEGACY_STATE_DIR", ROOT)
    if _legacy_dir:
        migrate_legacy_state(_legacy_dir, _state)
    # Memory written from this session lives with the project. The older shared file is still read
    # (and can be edited with /memory) but nothing a model says is ever written to it.
    from clogem.state.memory import project_memory_path as _project_memory_path

    GLOBAL_MEMORY_PATH = os.path.join(str(_state), "memory.json")
    MEMORY_PATH = _project_memory_path(workspace.root)

    memory_store = MemoryStore(MEMORY_PATH)
    global_memory_store = MemoryStore(GLOBAL_MEMORY_PATH)

    # Session journal — records tasks and written files for /resume
    _journal = SessionJournal(
        ROOT, path=os.path.join(str(_state), "session-history.jsonl")
    )
    _journal.begin_session()
    _resume_context: Optional[str] = None  # set by /resume or `clogem resume`

    _memory_error_shown: set = set()

    def _show_memory_error(store) -> None:
        if store.load_error and store.load_error not in _memory_error_shown:
            _memory_error_shown.add(store.load_error)
            console.print(Text(store.load_error, style=LOG_WARN), soft_wrap=True)

    def load_memory():
        mem = memory_store.load()
        _show_memory_error(memory_store)
        return mem

    def save_memory(data):
        memory_store.save(data)

    def format_memory_for_prompt(mem):
        merged = dict(mem)
        if os.path.isfile(GLOBAL_MEMORY_PATH):
            shared = global_memory_store.load()
            _show_memory_error(global_memory_store)
            for key in ("stack", "preferences", "constraints", "decisions"):
                merged[key] = list(shared.get(key) or []) + list(mem.get(key) or [])
            merged["notes"] = "\n".join(
                x for x in (str(shared.get("notes") or "").strip(), str(mem.get("notes") or "").strip()) if x
            )
        return memory_store.format_for_prompt(merged)

    # @ mention parser (quoted and unquoted paths). Image mentions are parsed from this
    # stream as regular @ paths and then filtered by extension (.png/.jpg/.webp).
    _AT_MENTION = re.compile(r'@"([^"]+)"|@\'([^\']+)\'|@([^\s@]+)')

    def _is_supported_image_path(path: str) -> bool:
        p = (path or "").lower()
        return p.endswith(".png") or p.endswith(".jpg") or p.endswith(".jpeg") or p.endswith(".webp")

    def extract_image_mentions(raw: str) -> List[str]:
        """
        Resolve @image mentions from raw task text to absolute paths under allowed roots.
        Supported extensions: .png, .jpg/.jpeg, .webp
        """
        if "@" not in (raw or ""):
            return []
        roots = _mention_roots_list()
        out: List[str] = []
        seen: Set[str] = set()
        for m in _AT_MENTION.finditer(raw or ""):
            rel = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if not rel or not _is_supported_image_path(rel):
                continue
            abs_p = _resolve_mention_path(rel)
            if not abs_p:
                continue
            if not _path_allowed_for_mention(abs_p, roots):
                continue
            if not os.path.isfile(abs_p):
                continue
            rp = os.path.realpath(abs_p)
            if rp in seen:
                continue
            seen.add(rp)
            out.append(rp)
        return out

    def _mention_roots_list() -> List[str]:
        roots: List[str] = []
        _cands = (workspace.launch_dir,) if workspace_restricted else (workspace.root, workspace.launch_dir)
        for r in _cands:
            try:
                rp = os.path.realpath(r)
                if os.path.isfile(rp):
                    rp = os.path.dirname(rp)
                if os.path.isdir(rp):
                    roots.append(rp)
            except OSError:
                continue
        wd = os.environ.get("CLOGEM_CODEX_WORKDIR", "").strip()
        if wd:
            try:
                rp = os.path.realpath(wd)
                if os.path.isdir(rp):
                    roots.append(rp)
            except OSError:
                pass
        out: List[str] = []
        for x in roots:
            if x not in out:
                out.append(x)
        return out

    def _path_allowed_for_mention(abs_path: str, roots: List[str]) -> bool:
        try:
            p = os.path.realpath(abs_path)
        except OSError:
            return False
        for root in roots:
            try:
                r = os.path.realpath(root)
                if not os.path.isdir(r):
                    continue
                if p == r or p.startswith(r + os.sep):
                    return True
            except OSError:
                continue
        return False

    def _resolve_mention_path(rel: str) -> Optional[str]:
        rel = rel.strip()
        if not rel or rel.startswith("-"):
            return None
        candidates: List[str] = []
        if os.path.isabs(rel):
            candidates.append(rel)
        else:
            candidates.append(os.path.join(os.getcwd(), rel))
            wd = os.environ.get("CLOGEM_CODEX_WORKDIR", "").strip()
            if wd:
                candidates.append(os.path.join(wd, rel))
        for c in candidates:
            try:
                if os.path.lexists(c):
                    return os.path.realpath(c)
            except OSError:
                continue
        return None

    def _read_pdf_for_mention(path: str, max_chars: int) -> str:
        """Best-effort PDF text extraction for @ mentions."""
        try:
            from pypdf import PdfReader  # type: ignore
        except Exception:
            return "[pdf extraction unavailable: install pypdf]"

        try:
            max_pages = max(1, int(os.environ.get("CLOGEM_AT_MAX_PDF_PAGES", "30")))
        except ValueError:
            max_pages = 30

        try:
            reader = PdfReader(path)
        except Exception as e:
            return f"[pdf read error: {e}]"

        total_pages = len(reader.pages)
        show_pages = min(total_pages, max_pages)
        out_parts: List[str] = []
        total = 0
        for i in range(show_pages):
            try:
                text = (reader.pages[i].extract_text() or "").strip()
            except Exception:
                text = ""
            if not text:
                text = f"[page {i + 1}: no extractable text]"
            block = f"\n\n--- PAGE {i + 1} ---\n{text}"
            if total + len(block) > max_chars:
                out_parts.append("\n\n[pdf text truncated by CLOGEM_AT_MAX_FILE_BYTES]")
                break
            out_parts.append(block)
            total += len(block)
        if total_pages > show_pages:
            out_parts.append(
                f"\n\n[pdf pages truncated: showing {show_pages}/{total_pages}; "
                f"set CLOGEM_AT_MAX_PDF_PAGES to increase]"
            )
        if not out_parts:
            return "[pdf contains no extractable text]"
        return "".join(out_parts).strip()

    def _read_file_for_mention(path: str, max_bytes: int) -> str:
        if path.lower().endswith(".pdf"):
            return _read_pdf_for_mention(path, max_bytes)
        try:
            with open(path, "rb") as f:
                raw = f.read(max_bytes + 1)
        except OSError as e:
            return f"[read error: {e}]"
        if len(raw) > max_bytes:
            chunk = raw[:max_bytes]
            if b"\x00" in chunk:
                return "[binary file omitted]"
            return (
                chunk.decode("utf-8", errors="replace")
                + "\n\n[truncated: file exceeds CLOGEM_AT_MAX_FILE_BYTES]"
            )
        if b"\x00" in raw:
            return "[binary file omitted]"
        return raw.decode("utf-8", errors="replace")

    def _dir_listing_for_mention(path: str, max_entries: int) -> str:
        from clogem.context.sensitive_paths import EXCLUDED_DIR_NAMES, is_sensitive_relpath

        lines: List[str] = []
        base = os.path.realpath(path)
        _ws = os.path.realpath(workspace.root)
        inside = base == _ws or base.startswith(_ws + os.sep)
        if inside and not workspace_restricted:
            from clogem.context.ignore import iter_workspace_files

            tree: Dict[str, Tuple[Set[str], Set[str]]] = {"": (set(), set())}
            for fp in iter_workspace_files(base):
                parts = os.path.relpath(fp, base).replace(os.sep, "/").split("/")
                if len(parts) > 4:
                    parts = parts[:4]
                    leaf_is_dir = True
                else:
                    leaf_is_dir = False
                cur = ""
                for i, name in enumerate(parts):
                    last = i == len(parts) - 1
                    d, f = tree.setdefault(cur, (set(), set()))
                    if last and not leaf_is_dir:
                        f.add(name)
                    else:
                        d.add(name)
                        nxt = f"{cur}/{name}" if cur else name
                        tree.setdefault(nxt, (set(), set()))
                    cur = f"{cur}/{name}" if cur else name

            stack = [""]
            while stack:
                cur = stack.pop()
                d, f = tree[cur]
                for name in sorted(d):
                    rel = f"{cur}/{name}" if cur else name
                    lines.append(rel + "/")
                    if len(lines) >= max_entries:
                        return "\n".join(lines) + "\n[directory listing truncated]"
                for name in sorted(f):
                    lines.append(f"{cur}/{name}" if cur else name)
                    if len(lines) >= max_entries:
                        return "\n".join(lines) + "\n[directory listing truncated]"
                stack.extend(f"{cur}/{n}" if cur else n for n in sorted(d, reverse=True))
            return "\n".join(lines) if lines else "(empty directory)"

        for root, dirs, files in os.walk(base):
            depth = root[len(base) :].count(os.sep)
            if depth > 3:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIR_NAMES]
            dirs.sort()
            files.sort()
            for name in dirs:
                fp = os.path.join(root, name)
                rel = os.path.relpath(fp, base)
                lines.append(rel + "/")
                if len(lines) >= max_entries:
                    return "\n".join(lines) + "\n[directory listing truncated]"
            for name in files:
                fp = os.path.join(root, name)
                rel = os.path.relpath(fp, base)
                if is_sensitive_relpath(rel):
                    continue
                lines.append(rel)
                if len(lines) >= max_entries:
                    return "\n".join(lines) + "\n[directory listing truncated]"
        return "\n".join(lines) if lines else "(empty directory)"

    def _scrub_context(text: str, what: str) -> str:
        """Mask secrets in a block of repository or tool output before it goes into a prompt."""
        clean, n = redact_with_count(text)
        if n:
            console.print(
                Text(f"Redacted {n} secret(s) found in {what} before sending.", style=LOG_WARN)
            )
        return clean

    def _mention_looks_secret(abs_path: str) -> bool:
        from clogem.context.sensitive_paths import is_sensitive_relpath

        try:
            rel = os.path.relpath(abs_path, _repo_root())
        except ValueError:
            rel = abs_path
        return is_sensitive_relpath(rel) or is_sensitive_relpath(os.path.basename(abs_path))

    def expand_at_mentions(raw: str) -> Tuple[str, str]:
        """Strip @path mentions from task; return (clean_task, attachment_block for prompts)."""
        if "@" not in raw:
            return raw, ""
        roots = _mention_roots_list()
        try:
            max_b = max(4096, int(os.environ.get("CLOGEM_AT_MAX_FILE_BYTES", "400000")))
        except ValueError:
            max_b = 400000
        try:
            max_total = max(8000, int(os.environ.get("CLOGEM_AT_MAX_TOTAL_CHARS", "120000")))
        except ValueError:
            max_total = 120000

        paths_order: List[str] = []

        def _collect(m) -> str:
            p = m.group(1) or m.group(2) or m.group(3)
            if p:
                paths_order.append(p.strip())
            return ""

        clean = _AT_MENTION.sub(_collect, raw)
        clean = re.sub(r"\s+", " ", clean).strip()
        if not paths_order:
            return raw, ""

        seen = set()
        chunks: List[str] = []
        total = 0
        redacted_total = [0]
        blocked_names: List[str] = []
        symbol_index_enabled = (
            os.environ.get("CLOGEM_SYMBOL_INDEX", "1").strip().lower()
            not in ("0", "false", "no", "off", "disabled")
        )
        symbol_note = ""
        symbol_note_added = False
        symbol_index_caches = getattr(expand_at_mentions, "_symbol_index_cache", None)
        if not isinstance(symbol_index_caches, dict):
            symbol_index_caches = {}
            setattr(expand_at_mentions, "_symbol_index_cache", symbol_index_caches)
        for rel in paths_order:
            if rel in seen:
                continue
            seen.add(rel)
            abs_p = _resolve_mention_path(rel)
            if abs_p and _path_allowed_for_mention(abs_p, roots) and _mention_looks_secret(abs_p):
                chunks.append(
                    f"### @{rel}\nBlocked: this file looks like a secret (keys, credentials or an "
                    f".env file), so it was not read or sent.\n\n"
                )
                total += len(chunks[-1])
                blocked_names.append(rel)
                continue
            if not abs_p or not _path_allowed_for_mention(abs_p, roots):
                # Symbol resolution (ctags/universal-ctags) best-effort:
                # allow `@MyClassName` to inline the definition snippet.
                injected_symbol = False
                if symbol_index_enabled:
                    try:
                        from clogem.context.symbols import SymbolIndex

                        sym_root = os.path.realpath(_repo_root())
                        symbol_index = symbol_index_caches.get(sym_root)
                        if symbol_index is None:
                            symbol_index = SymbolIndex(_repo_root())
                            symbol_index_caches[sym_root] = symbol_index
                        from clogem.context.symbols import symbol_lookup_note

                        symbol_note = symbol_lookup_note(symbol_index)
                        res = symbol_index.resolve_symbol_to_snippet(
                            rel, context_lines=20, max_chars=max_b
                        )
                        if res and _path_allowed_for_mention(res.tag.path, roots):
                            try:
                                label = os.path.relpath(res.tag.path, _repo_root())
                            except ValueError:
                                label = res.tag.path
                            _snip, _n_red = redact_with_count(res.snippet)
                            redacted_total[0] += _n_red
                            block = (
                                f"### @{rel} (symbol in {label}:{res.start_line}-{res.end_line})\n"
                                f"```\n{_snip}\n```\n\n"
                            )
                            if total + len(block) <= max_total:
                                chunks.append(block)
                                total += len(block)
                                injected_symbol = True
                    except Exception:
                        injected_symbol = False

                if injected_symbol:
                    continue

                chunks.append(
                    f"### @{rel}\nNot found or not allowed (paths must stay under the project, "
                    f"current working directory, or CLOGEM_CODEX_WORKDIR).\n\n"
                )
                if symbol_note and not symbol_note_added:
                    chunks[-1] += f"{symbol_note}\n\n"
                    symbol_note_added = True
                total += len(chunks[-1])
                continue
            try:
                label = os.path.relpath(abs_p, _repo_root())
            except ValueError:
                label = abs_p
            if os.path.isfile(abs_p):
                body = _read_file_for_mention(abs_p, max_b)
            elif os.path.isdir(abs_p):
                body = _dir_listing_for_mention(abs_p, 100)
            else:
                body = "[not a file or directory]"
            body, _n_red = redact_with_count(body)
            redacted_total[0] += _n_red
            block = f"### {label}\n```\n{body}\n```\n\n"
            if total + len(block) > max_total:
                chunks.append(
                    f"[@ context truncated: total size exceeds CLOGEM_AT_MAX_TOTAL_CHARS={max_total}]\n"
                )
                break
            total += len(block)
            chunks.append(block)

        if blocked_names:
            console.print(
                Text(
                    "Blocked (looks like a secret, not sent): " + ", ".join(f"@{n}" for n in blocked_names),
                    style=LOG_WARN,
                )
            )
        if redacted_total[0]:
            console.print(
                Text(
                    f"Redacted {redacted_total[0]} secret(s) found in attached files before sending.",
                    style=LOG_WARN,
                )
            )
        if not chunks:
            return clean or raw, ""
        header = "## Referenced files and folders (@ mentions)\n\n"
        attach = wrap_untrusted(
            "files and folders the user attached with @", header + "".join(chunks)
        )
        if not clean:
            clean = "(Task text is empty; use the @ references and CODEX.md for intent.)"
        return clean, attach

    def _wall_clock() -> str:
        """Local wall time only (no UTC-style suffix — avoids confusion on Windows)."""
        return time.strftime("%H:%M:%S", time.localtime())

    def _parse_github_repo_ref(raw: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        from clogem.integrations.git_workflow import parse_github_repo_ref

        return parse_github_repo_ref(raw)

    def _github_repo_info(owner: str, repo: str) -> str:
        url = f"https://api.github.com/repos/{owner}/{repo}"
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "clogem-cli"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        except urllib.error.HTTPError as e:
            return f"GitHub API error: HTTP {e.code} ({e.reason})"
        except Exception as e:
            return f"GitHub API error: {e}"
        if not isinstance(data, dict):
            return "GitHub API returned unexpected response."

        desc = (data.get("description") or "").strip() or "(no description)"
        stars = data.get("stargazers_count", 0)
        forks = data.get("forks_count", 0)
        lang = data.get("language") or "unknown"
        lic = data.get("license")
        lic_name = (lic.get("spdx_id") if isinstance(lic, dict) else None) or "unknown"
        branch = data.get("default_branch") or "main"
        return (
            f"{owner}/{repo}\n"
            f"- Description: {desc}\n"
            f"- Stars: {stars}   Forks: {forks}\n"
            f"- Language: {lang}   License: {lic_name}\n"
            f"- Default branch: {branch}\n"
            f"- Clone URL: https://github.com/{owner}/{repo}.git"
        )

    _TOKEN_TOTAL_PATTERNS = (
        re.compile(r"tokens?\s+used[:\s]+([\d,]+)", re.I),
        re.compile(r"total\s+tokens?[:\s]+([\d,]+)", re.I),
        re.compile(r"(?:^|\s)([\d,]+)\s+tokens?\s+used", re.I),
        re.compile(r"total[_\s-]*token[_\s-]*count[:=\s]+([\d,]+)", re.I),
        re.compile(r'"totalTokenCount"\s*:\s*([\d,]+)', re.I),
        re.compile(r'"tokenCount"\s*:\s*([\d,]+)', re.I),
    )
    _TOKEN_IN_PATTERNS = (
        re.compile(r"input\s+tokens?[:=\s]+([\d,]+)", re.I),
        re.compile(r"prompt\s+tokens?[:=\s]+([\d,]+)", re.I),
        re.compile(r'"inputTokenCount"\s*:\s*([\d,]+)', re.I),
        re.compile(r'"promptTokenCount"\s*:\s*([\d,]+)', re.I),
    )
    _TOKEN_OUT_PATTERNS = (
        re.compile(r"output\s+tokens?[:=\s]+([\d,]+)", re.I),
        re.compile(r"completion\s+tokens?[:=\s]+([\d,]+)", re.I),
        re.compile(r'"outputTokenCount"\s*:\s*([\d,]+)', re.I),
        re.compile(r'"candidatesTokenCount"\s*:\s*([\d,]+)', re.I),
        re.compile(r'"completionTokenCount"\s*:\s*([\d,]+)', re.I),
    )

    def _extract_tokens_from_text(text: str) -> Optional[int]:
        """Best-effort token extraction across Codex/Gemini output formats."""
        if not text or not text.strip():
            return None
        for pat in _TOKEN_TOTAL_PATTERNS:
            m = pat.search(text)
            if m:
                try:
                    return int(m.group(1).replace(",", ""))
                except ValueError:
                    continue

        in_count = None
        out_count = None
        for pat in _TOKEN_IN_PATTERNS:
            m = pat.search(text)
            if m:
                try:
                    in_count = int(m.group(1).replace(",", ""))
                    break
                except ValueError:
                    continue
        for pat in _TOKEN_OUT_PATTERNS:
            m = pat.search(text)
            if m:
                try:
                    out_count = int(m.group(1).replace(",", ""))
                    break
                except ValueError:
                    continue
        if in_count is not None and out_count is not None:
            return in_count + out_count
        if in_count is not None:
            return in_count
        if out_count is not None:
            return out_count
        return None

    def _record_tokens(provider: str, text: str) -> None:
        n = _extract_tokens_from_text(text)
        if n is None:
            return
        session_tokens[provider] = session_tokens.get(provider, 0) + n

    def _token_turn_footer() -> None:
        """Summarize parsed token counts for the current user turn."""
        c = int(session_tokens.get("codex", 0) or 0)
        g = int(session_tokens.get("gemini", 0) or 0)
        k = int(session_tokens.get("grok", 0) or 0)
        if c == 0 and g == 0 and k == 0:
            return
        else:
            console.print(
                Text(
                    f"[clogem] Token estimates this turn (parsed from CLI text): "
                    f"codex ~{c}, gemini ~{g}, grok ~{k}",
                    style=MUTED,
                )
            )

    def _llm_timeout(status_msg: str, explicit: Optional[int] = None, *, floor: int = 0) -> int:
        """Research turns get a long quiet window. Other calls keep the configured timeout."""
        base = explicit if explicit is not None else (_subprocess_timeout_sec() or 60)
        return turn_timeout(status_msg, base, floor=floor)

    def _subprocess_timeout_sec() -> Optional[int]:
        return settings.subprocess_timeout_sec

    def _task_preview(task: str, max_len: int = 90) -> str:
        preview = re.sub(r"\s+", " ", task.strip())
        if len(preview) > max_len:
            preview = preview[: max_len - 3] + "..."
        return preview

    def _say(msg: str) -> None:
        """Colored narration (Rich); readable in every terminal that supports ANSI."""
        if msg.startswith("[clogem] START:"):
            console.print(Text(msg, style=LOG_START))
        elif msg.startswith("[clogem] DONE:"):
            console.print(Text(msg, style=LOG_DONE))
        elif msg.startswith("[clogem] WARNING"):
            console.print(Text(msg, style=LOG_WARN))
        elif msg.startswith("[clogem] ERROR"):
            console.print(Text(msg, style=LOG_ERR))
        elif msg.startswith("[clogem]"):
            console.print(Text(msg, style=TITLE))
        elif msg.startswith("  ") and (" > " in msg or " ok " in msg):
            console.print(Text(msg, style=LOG_TRACE))
        elif msg.strip().startswith("[ok]"):
            console.print(Text(msg, style=LOG_OK))
        else:
            console.print(msg)

    def live_reasoning_banner_build(task: str, mem_block: str) -> None:
        return

    def live_reasoning_banner_chat(task: str) -> None:
        return

    def trace_doing(msg: str) -> None:
        logger.debug("doing: %s", msg)

    def trace_done(msg: str) -> None:
        logger.debug("done: %s", msg)

    async def trace_doing_async(msg: str) -> None:
        await asyncio.to_thread(trace_doing, msg)

    async def trace_done_async(msg: str) -> None:
        await asyncio.to_thread(trace_done, msg)

    def section_heading(label: str) -> None:
        _say("")
        _say(f"---------- {label} ----------")

    def section_rule(label: str) -> None:
        section_heading(label)

    _SPINNER_DIM = "\033[2m"
    _SPINNER_RESET = "\033[0m"
    _TEAM_STATUS: Dict[str, str] = {}
    _TEAM_RENDER_LINES = {"count": 0}
    _TEAM_KEY_VAR = contextvars.ContextVar("clogem_team_key", default="")

    def _render_team_status_board() -> None:
        import sys as _sys

        items = sorted(_TEAM_STATUS.items())
        if not items and _TEAM_RENDER_LINES["count"] == 0:
            return
        # Move cursor up to redraw previous board.
        for _ in range(_TEAM_RENDER_LINES["count"]):
            _sys.stdout.write("\x1b[1A")
        lines: List[str] = []
        if items:
            lines.append("  Team Status:")
            for k, v in items:
                lines.append(f"   - {k}: {v}")
        else:
            lines.append("")
        _TEAM_RENDER_LINES["count"] = len(lines)
        for ln in lines:
            _sys.stdout.write("\r\x1b[2K" + ln + "\n")
        _sys.stdout.flush()

    _ACTIVITY_FRAMES = ACTIVITY_FRAMES

    def _activity_name(label: str) -> str:
        name = (label or "working").split(":", 1)[0].strip() or "working"
        if name.lower().startswith("orchestrator"):
            return "Compiling"
        return name[:1].upper() + name[1:]

    def _activity_note(stderr: str, code: int) -> str:
        from clogem.ui import activity_note

        return activity_note(stderr, code)

    def _gemini_error_is_final(text: str) -> bool:
        from clogem.ui import gemini_error_is_final

        return gemini_error_is_final(text)

    def _result_detail(out) -> str:
        parts = (
            getattr(out, "stderr", "") or "",
            getattr(out, "error", "") or "",
        )
        return "\n".join(part for part in parts if part)

    def _activity_finish(label: str, *, ok: bool, note: str, elapsed: float) -> None:
        import sys as _sys

        name = _activity_name(label)
        if ok:
            tail = f"  {elapsed:.0f}s" if elapsed >= 1 else ""
            _sys.stdout.write(
                f"{ACTIVITY_DIM}  ·  {name}{tail}{ACTIVITY_RESET}\n"
            )
        else:
            _sys.stdout.write(
                f"{ACTIVITY_BAD}  ·  {name}  {note}{ACTIVITY_RESET}\n"
            )
        _sys.stdout.flush()
        if not ok:
            logger.debug("activity failed label=%s note=%s", label, note)

    def _run_with_ascii_progress(label: str, fn):
        """One in-place status line, then a single finished line."""
        import sys as _sys

        stop = threading.Event()
        t0 = time.monotonic()
        name = _activity_name(label)

        def _spin() -> None:
            i = 0
            while not stop.is_set():
                ch = _ACTIVITY_FRAMES[i % len(_ACTIVITY_FRAMES)]
                _sys.stdout.write(
                    f"\r\x1b[2K  {ACTIVITY_ACCENT}{ch}{ACTIVITY_RESET}  {ACTIVITY_INK}{name}{ACTIVITY_RESET}"
                )
                _sys.stdout.flush()
                time.sleep(0.08)
                i += 1

        th = threading.Thread(target=_spin, daemon=True)
        th.start()
        out = None
        try:
            out = fn()
        finally:
            stop.set()
            th.join(timeout=2.0)
            _sys.stdout.write("\r\x1b[2K")
            _sys.stdout.flush()
        elapsed = time.monotonic() - t0
        ok = not hasattr(out, "returncode") or getattr(out, "returncode", 0) == 0
        note = ""
        if not ok:
            note = _activity_note(
                _result_detail(out),
                getattr(out, "returncode", 1),
            )
        _activity_finish(label, ok=ok, note=note, elapsed=elapsed)
        return out

    async def _run_with_ascii_progress_async(label: str, coro_factory):
        """
        Async ASCII spinner for non-blocking SDK calls.
        Keeps terminal responsive while awaiting model coroutines.
        """
        import sys as _sys

        stop = asyncio.Event()
        t0 = time.monotonic()
        name = _activity_name(label)
        team_key = _TEAM_KEY_VAR.get() or ""

        async def _spin() -> None:
            i = 0
            while not stop.is_set():
                ch = _ACTIVITY_FRAMES[i % len(_ACTIVITY_FRAMES)]
                if team_key:
                    _TEAM_STATUS[team_key] = name
                    _render_team_status_board()
                else:
                    _sys.stdout.write(
                        f"\r\x1b[2K  {ACTIVITY_ACCENT}{ch}{ACTIVITY_RESET}  {ACTIVITY_INK}{name}{ACTIVITY_RESET}"
                    )
                    _sys.stdout.flush()
                i += 1
                await asyncio.sleep(0.08)

        spin_task = asyncio.create_task(_spin())
        out = None
        try:
            out = await coro_factory()
        finally:
            stop.set()
            try:
                await spin_task
            except Exception:
                pass
            if team_key:
                _TEAM_STATUS[team_key] = name
                _render_team_status_board()
            else:
                _sys.stdout.write("\r\x1b[2K")
                _sys.stdout.flush()
        elapsed = time.monotonic() - t0
        if not team_key:
            ok = not hasattr(out, "returncode") or getattr(out, "returncode", 0) == 0
            note = ""
            if not ok:
                detail = _result_detail(out)
                note = _activity_note(detail, getattr(out, "returncode", 1))
                logger.debug("hidden stderr for %s: %s", label, detail[:2000])
            _activity_finish(label, ok=ok, note=note, elapsed=elapsed)
        return out

    async def _stream_sdk_response(
        label: str,
        provider: str,
        gen_factory,
    ) -> Tuple[str, str, int]:
        """
        Stream tokens from gen_factory() to stdout as they arrive.
        Returns (full_text, error, returncode) — same shape as run_codex/run_gemini/run_claude.
        Falls back gracefully: if the generator raises before any output, returns an error
        result so the caller can try the non-streaming path.
        """
        import sys as _sys

        parts: List[str] = []
        logger.debug("stream %s", label)
        _sys.stdout.write("\n")
        _sys.stdout.flush()
        try:
            async for chunk in gen_factory():
                if chunk:
                    _sys.stdout.write(chunk)
                    _sys.stdout.flush()
                    parts.append(chunk)
        except Exception as exc:
            _sys.stdout.write("\n")
            _sys.stdout.flush()
            return "", str(exc), 1
        _sys.stdout.write("\n")
        _sys.stdout.flush()
        text = "".join(parts).strip()
        _record_tokens(provider, text)
        return text, "", 0

    async def run_cmd(
        cmd: List[str],
        status_msg: Optional[str] = None,
        *,
        provider: Optional[str] = None,
        input_text: Optional[str] = None,
    ) -> Tuple[str, str, int]:
        to = _subprocess_timeout_sec()
        exe_name = os.path.basename(cmd[0]).lower() if cmd else ""
        is_gemini_cli = "gemini" in exe_name
        is_codex_cli = "codex" in exe_name

        async def _run_async():
            kw = {"capture_output": True, "text": True}
            if to is not None:
                low = (status_msg or "").lower()
                if "research" in low:
                    kw["timeout"] = max(to, 300)
                elif is_gemini_cli:
                    kw["timeout"] = max(to, 120)
                elif is_codex_cli:
                    kw["timeout"] = max(to, 180)
                else:
                    kw["timeout"] = to
            # A provider CLI gets only its own credentials; anything else gets none.
            env = provider_env(provider) if provider else local_command_env()
            if is_gemini_cli and _workspace_trust_cache["value"]:
                env.setdefault("GEMINI_CLI_TRUST_WORKSPACE", "true")
            kw["env"] = env
            if input_text is not None:
                kw["input"] = input_text
            try:
                return await asyncio.to_thread(subprocess.run, cmd, **kw)
            except subprocess.TimeoutExpired:
                timeout_used = kw.get("timeout", to)
                msg = (
                    f"subprocess timed out after {timeout_used}s "
                    f"(set CLOGEM_SUBPROCESS_TIMEOUT_SEC to adjust)"
                )
                logger.debug("%s", msg)
                # Return a non-zero result instead of raising so callers can
                # gracefully fallback (e.g., /research -> orchestrator).
                return subprocess.CompletedProcess(
                    cmd,
                    124,
                    stdout="",
                    stderr=msg,
                )
            except OSError as exc:
                logger.debug("command failed to start", exc_info=True)
                return subprocess.CompletedProcess(
                    cmd,
                    1,
                    stdout="",
                    stderr=str(exc),
                )

        if status_msg:
            result = await _run_with_ascii_progress_async(status_msg, _run_async)
        else:
            result = await _run_async()
        return result.stdout or "", result.stderr or "", result.returncode

    def _auto_permissions_from_env() -> Optional[bool]:
        raw = os.environ.get("CLOGEM_AUTO_PERMISSIONS", "").strip().lower()
        if raw in ("1", "y", "yes", "true", "on"):
            return True
        if raw in ("0", "n", "no", "false", "off"):
            return False
        return None

    # Remembered answers from the user's config; changed by /permissions and by answering the prompt.
    _saved_permissions = {
        "auto_permissions": getattr(settings, "auto_permissions", ""),
        "local_commands": getattr(settings, "local_commands", ""),
    }

    def _save_permission(key: str, value: str) -> None:
        from clogem.core.config_loader import set_user_config_value

        try:
            path = set_user_config_value(key, value)
            _saved_permissions[key] = value
            console.print(Text(f"Saved your answer ({key} = {value}) in {path}.", style=MUTED), soft_wrap=True)
        except (OSError, ValueError):
            logger.debug("Could not save %s", key, exc_info=True)

    def _ask_yes_no(question: str, remember_question: str) -> tuple:
        """Plain stdin prompts (not Rich) to avoid terminal state issues after subprocess crashes."""
        try:
            ans_raw = input(question)
        except EOFError:
            return False, False
        granted = re.sub(r"[^a-zA-Z]", "", (ans_raw or "").strip()).lower() in ("", "y", "yes")
        try:
            rem_raw = input(remember_question)
        except EOFError:
            rem_raw = "n"
        remember = re.sub(r"[^a-zA-Z]", "", (rem_raw or "").strip()).lower() in ("", "y", "yes")
        return granted, remember

    def ensure_auto_permissions() -> None:
        """
        Codex/Gemini often block in headless mode until approvals are granted. The answer is asked
        once, remembered in the user's config, and only trusted again in folders the user trusts.
        """
        if auto_permissions["granted"] is not None:
            return
        from clogem.services.permissions import decide

        def _ask() -> tuple:
            console.print()
            console.print(
                Text(
                    "Codex and Gemini need permission to work without stopping to ask you each time. "
                    "Gemini's --yolo auto-approves every tool call it makes, including shell commands. "
                    "Codex's workspace-write with --approve-for-me lets it edit files in this workspace "
                    "without asking.",
                    style=MUTED,
                ),
                soft_wrap=True,
            )
            return _ask_yes_no(
                "Allow both? [Y/n]: ", "Remember this answer for next time? [Y/n]: "
            )

        decision = decide(
            god_mode=bool(settings.god_mode),
            env_value=_auto_permissions_from_env(),
            saved=_saved_permissions["auto_permissions"],
            trusted=_workspace_trusted(),
            require_trust=True,
            interactive=sys.stdin.isatty(),
            ask=_ask,
            save=lambda v: _save_permission("auto_permissions", v),
        )
        auto_permissions["granted"] = decision.granted
        if decision.note:
            console.print(Text(f"[clogem] {decision.note}", style=LOG_WARN), soft_wrap=True)
        if not decision.granted and decision.source == "asked":
            console.print(
                Text(
                    "Continuing without automatic Codex approval or Gemini --yolo. If subprocesses hang or exit "
                    "with approval errors, run /permissions yes.",
                    style=LOG_WARN,
                ),
                soft_wrap=True,
            )

    def _run_permissions_from_env() -> Optional[bool]:
        raw = os.environ.get("CLOGEM_ALLOW_LOCAL_COMMANDS", "").strip().lower()
        if raw in ("1", "y", "yes", "true", "on"):
            return True
        if raw in ("0", "n", "no", "false", "off"):
            return False
        return None

    def ensure_run_permissions() -> None:
        """Ask once before running local commands (/run, /test, /lint, /github/clone), and remember the answer."""
        if run_permissions["granted"] is not None:
            return
        from clogem.services.permissions import decide

        def _ask() -> tuple:
            console.print()
            console.print(
                Text(
                    "Local tools (/run, /test, /lint, /github/clone) and generated-code runs execute "
                    "commands on your machine with your own permissions and network access. They get "
                    "a copy of your environment without API keys and tokens, but there is no container "
                    "isolation unless you use --validation-docker.",
                    style=MUTED,
                ),
                soft_wrap=True,
            )
            granted, remember = _ask_yes_no(
                "Allow local commands? [y/N]: ", "Remember this answer for next time? [Y/n]: "
            )
            return granted, remember

        decision = decide(
            god_mode=bool(settings.god_mode),
            env_value=_run_permissions_from_env(),
            saved=_saved_permissions["local_commands"],
            trusted=True,
            require_trust=False,
            interactive=sys.stdin.isatty(),
            ask=_ask,
            save=lambda v: _save_permission("local_commands", v),
            denied_note="Non-interactive stdin: not prompting to run local commands. Set CLOGEM_ALLOW_LOCAL_COMMANDS=yes to enable.",
        )
        run_permissions["granted"] = decision.granted
        if decision.note:
            console.print(Text(f"[clogem] {decision.note}", style=LOG_WARN), soft_wrap=True)
        if not decision.granted and decision.source == "asked":
            console.print(
                Text(
                    "Continuing with no local command execution. Use /ask or code-only turns instead.",
                    style=LOG_WARN,
                )
            )

    def _shlex_split_cmd(raw: str) -> List[str]:
        import shlex
        return shlex.split(raw, posix=os.name != "nt")

    def _contains_shell_operators(raw: str) -> bool:
        # Reject compound shell syntax to avoid injection when shell=False.
        forbidden = ("&&", "||", ";", "|", ">", "<", "`", "$(", "\n", "\r")
        return any(x in raw for x in forbidden)

    def _repo_root() -> str:
        return workspace.root

    _RUN_ALLOW_EXECUTABLES = set(ALLOWED_EXECUTABLES)

    def _run_local_command(cmd_raw: str, label: str, cwd: Optional[str] = None) -> Tuple[int, str, str]:
        ensure_run_permissions()
        if not run_permissions.get("granted"):
            return 1, "", "Local command execution denied by user permission."
        if not cmd_raw or not cmd_raw.strip():
            return 1, "", "Empty command."
        if _contains_shell_operators(cmd_raw):
            return 1, "", "Command rejected: compound shell syntax is not allowed."

        args = _shlex_split_cmd(cmd_raw.strip())
        if not args:
            return 1, "", "Empty command."
        ok, reason = validate_local_command_args(args, label)
        if not ok:
            return 1, "", reason

        proc = _run_proc(args, cwd=cwd or _repo_root())
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    def _read_json_file(path: str) -> Optional[dict]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _repo_has(rel_path: str) -> bool:
        return os.path.isfile(os.path.join(_repo_root(), rel_path))

    def _repo_has_dir(rel_path: str) -> bool:
        return os.path.isdir(os.path.join(_repo_root(), rel_path))

    def _detect_repo_kind() -> str:
        # Node-like
        if _repo_has("package.json"):
            if _repo_has("pnpm-lock.yaml"):
                return "node-pnpm"
            if _repo_has("yarn.lock"):
                return "node-yarn"
            return "node-npm"
        # Python-like
        if _repo_has("pyproject.toml") or _repo_has("requirements.txt") or _repo_has("setup.cfg"):
            if _repo_has("poetry.lock"):
                return "python-poetry"
            if _repo_has("pdm.lock"):
                return "python-pdm"
            return "python"
        # Go / Rust
        if _repo_has("go.mod"):
            return "go"
        if _repo_has("Cargo.toml"):
            return "rust"
        return "unknown"

    def _select_node_script(package_json: dict, key: str) -> Optional[str]:
        scripts = package_json.get("scripts")
        if not isinstance(scripts, dict):
            return None
        v = scripts.get(key)
        if isinstance(v, str) and v.strip():
            return key
        return None

    def _select_test_cmd() -> Optional[str]:
        kind = _detect_repo_kind()
        if kind in ("node-npm", "node-pnpm", "node-yarn"):
            pj = _read_json_file(os.path.join(_repo_root(), "package.json")) or {}
            if _select_node_script(pj, "test"):
                if kind == "node-pnpm":
                    return "pnpm run test"
                if kind == "node-yarn":
                    return "yarn test"
                return "npm run test"
            if kind == "node-pnpm":
                return "pnpm test"
            if kind == "node-yarn":
                return "yarn test"
            return "npm test"
        if kind == "python-poetry":
            return "poetry run pytest"
        if kind == "python-pdm":
            return "pdm run pytest"
        if kind == "python":
            # Best-effort: use python -m pytest so it works even without a global pytest script.
            return "python -m pytest"
        if kind == "go":
            return "go test ./..."
        if kind == "rust":
            return "cargo test"
        return None

    def _select_lint_cmd() -> Optional[str]:
        kind = _detect_repo_kind()
        if kind in ("node-npm", "node-pnpm", "node-yarn"):
            pj = _read_json_file(os.path.join(_repo_root(), "package.json")) or {}
            if _select_node_script(pj, "lint"):
                if kind == "node-pnpm":
                    return "pnpm run lint"
                if kind == "node-yarn":
                    return "yarn lint"
                return "npm run lint"
            if _select_node_script(pj, "eslint"):
                if kind == "node-pnpm":
                    return "pnpm run eslint"
                if kind == "node-yarn":
                    return "yarn eslint"
                return "npm run eslint"
            return None
        if kind == "python-poetry":
            if shutil.which("ruff"):
                return "poetry run ruff check ."
            if shutil.which("flake8"):
                return "poetry run flake8 ."
            return None
        if kind == "python-pdm":
            if shutil.which("ruff"):
                return "pdm run ruff check ."
            if shutil.which("flake8"):
                return "pdm run flake8 ."
            return None
        if kind == "python":
            # Choose ruff first if available.
            if shutil.which("ruff"):
                return "python -m ruff check ."
            if shutil.which("flake8"):
                return "python -m flake8 ."
            return None
        if kind == "go":
            if shutil.which("golangci-lint"):
                return "golangci-lint run"
            return None
        if kind == "rust":
            return "cargo clippy -- -D warnings"
        return None

    def _select_typecheck_cmd() -> Optional[str]:
        """Best-effort: run TypeScript typecheck when tsconfig exists."""
        kind = _detect_repo_kind()
        if kind not in ("node-npm", "node-pnpm", "node-yarn"):
            if kind in ("python", "python-poetry", "python-pdm"):
                typecheck_pyright_on = (
                    os.environ.get("CLOGEM_TYPECHECK_PYRIGHT", "1").strip().lower()
                    not in ("0", "false", "no", "off", "disabled")
                )
                if not typecheck_pyright_on:
                    return None
                # Best-effort Pyright type checking for Python projects.
                if shutil.which("pyright"):
                    # Uses pyright's config discovery when a pyrightconfig.json exists.
                    if kind == "python-poetry":
                        return "poetry run pyright --verifytypes ."
                    if kind == "python-pdm":
                        return "pdm run pyright --verifytypes ."
                    return "pyright --verifytypes ."
                return None
            if kind == "go":
                # Best-effort static/type-ish check for Go.
                return "go test ./..."
            if kind == "rust":
                return "cargo check"
            return None
        if _repo_has("tsconfig.json"):
            if kind == "node-pnpm":
                return "pnpm exec tsc --noEmit"
            if kind == "node-yarn":
                return "yarn tsc --noEmit"
            return "npx tsc --noEmit"
        return None

    def _run_local_command_in_cwd(
        cmd_raw: str, label: str, cwd: str
    ) -> Tuple[int, str, str]:
        """
        Same allowlist + permission rules as _run_local_command, but executes
        inside provided cwd (used for sandboxed validation).
        """
        ensure_run_permissions()
        if not run_permissions.get("granted"):
            return 1, "", "Local command execution denied by user permission."
        if not cmd_raw or not cmd_raw.strip():
            return 1, "", "Empty command."
        if _contains_shell_operators(cmd_raw):
            return 1, "", "Command rejected: compound shell syntax is not allowed."

        args = _shlex_split_cmd(cmd_raw.strip())
        if not args:
            return 1, "", "Empty command."
        ok, reason = validate_local_command_args(args, label)
        if not ok:
            return 1, "", reason

        proc = _run_proc(args, cwd=cwd)
        return proc.returncode, proc.stdout or "", proc.stderr or ""

    def _sandbox_copy_repo_for_validation() -> Tuple[str, str]:
        """
        Create a temp copy of the repo and run tests there.
        This reduces risk of generated test code deleting/mutating host files.
        """
        import tempfile

        src = _repo_root()
        sandbox_root = tempfile.mkdtemp(prefix="clogem-validate-")
        include_node_modules = (
            os.environ.get("CLOGEM_SANDBOX_INCLUDE_NODE_MODULES", "").strip().lower()
            in ("1", "true", "yes", "on")
        )

        # Fast path: copy git-tracked files + session-written untracked extras.
        try:
            from clogem.safety.validation import copy_repo_to_sandbox_with_extras

            ignore_prefixes = (
                ("node_modules/", ".git/") if not include_node_modules else (".git/",)
            )
            used_git, _copied = copy_repo_to_sandbox_with_extras(
                src,
                sandbox_root,
                extra_rel_paths=list(session.written_files),
                extra_ignore_prefixes=ignore_prefixes,
            )
            if used_git:
                return sandbox_root, src
        except Exception:
            # If anything goes wrong, fall back to a safer full copy below.
            pass

        # Fallback: full copy with an ignore list (slower, but robust).
        ignore_dirs = [
            ".git",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            ".tox",
            ".venv",
            "dist",
            "build",
            ".cursor-server",
        ]
        if not include_node_modules:
            ignore_dirs.append("node_modules")

        ignore_patterns = list(ignore_dirs)

        from clogem.safety.validation import make_copytree_ignore

        shutil.copytree(
            src,
            sandbox_root,
            ignore=make_copytree_ignore(src, set(ignore_patterns)),
            dirs_exist_ok=False,
        )
        return sandbox_root, src

    def _normalize_sandbox_paths(text: str, sandbox_root: str) -> str:
        if not text:
            return ""
        return text.replace(sandbox_root + os.sep, "")

    def _docker_available() -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            proc = subprocess.run(
                ["docker", "version"],
                capture_output=True,
                text=True,
                timeout=10,
                env=local_command_env(),
            )
            return proc.returncode == 0
        except Exception:
            return False

    def _docker_run_tokens(
        image: str, tokens: List[str], *, sandbox_root: str, phase: str = "run"
    ) -> Tuple[int, str, str]:
        from clogem.safety.docker_validation import docker_run_argv

        to = _subprocess_timeout_sec()
        uid_gid = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else None
        cmd = docker_run_argv(
            image=image,
            tokens=tokens,
            sandbox_root=sandbox_root,
            phase=phase,
            uid_gid=uid_gid,
            network=os.environ.get("CLOGEM_VALIDATION_NETWORK", "").strip().lower()
            in ("1", "true", "yes", "on"),
        )
        try:
            kw = {"capture_output": True, "text": True, "env": local_command_env()}
            if to is not None:
                kw["timeout"] = to
            proc = subprocess.run(cmd, **kw)
            return proc.returncode, proc.stdout or "", proc.stderr or ""
        except subprocess.TimeoutExpired:
            return 1, "", "docker command timed out"
        except OSError as e:
            return 1, "", f"docker command failed: {e}"

    def _docker_validate_cmd_tokens(cmd_raw: str, label: str) -> Optional[List[str]]:
        """
        Enforce the same safety rules as local execution:
        - no shell operators
        - executable must be allowlisted
        """
        if _contains_shell_operators(cmd_raw):
            return None
        args = _shlex_split_cmd(cmd_raw.strip())
        if not args:
            return None
        ok, _reason = validate_local_command_args(args, label)
        if not ok:
            return None
        return args

    def _docker_install_deps_if_needed(repo_kind: str, sandbox_root: str) -> str:
        """
        Best-effort dependency install inside container so tests/lint can run.
        Returns a short feedback string (empty if nothing to do).
        """
        from clogem.safety.docker_validation import plan_docker_dependency_install

        py_image = os.environ.get("CLOGEM_DOCKER_PY_IMAGE", "python:3.12-slim").strip()
        node_image = (
            os.environ.get("CLOGEM_DOCKER_NODE_IMAGE", "node:20-slim").strip()
        )

        signals = {
            "package-lock.json": os.path.isfile(
                os.path.join(sandbox_root, "package-lock.json")
            ),
            "package.json": os.path.isfile(os.path.join(sandbox_root, "package.json")),
            "pnpm-lock.yaml": os.path.isfile(
                os.path.join(sandbox_root, "pnpm-lock.yaml")
            ),
            "yarn.lock": os.path.isfile(os.path.join(sandbox_root, "yarn.lock")),
            "requirements.txt": os.path.isfile(
                os.path.join(sandbox_root, "requirements.txt")
            ),
            "pyproject.toml": os.path.isfile(
                os.path.join(sandbox_root, "pyproject.toml")
            ),
            "setup.py": os.path.isfile(os.path.join(sandbox_root, "setup.py")),
            "poetry.lock": os.path.isfile(os.path.join(sandbox_root, "poetry.lock")),
            "pdm.lock": os.path.isfile(os.path.join(sandbox_root, "pdm.lock")),
        }

        plan = plan_docker_dependency_install(repo_kind, signals)
        if not plan.commands:
            return ""

        if plan.image_family == "node":
            image = node_image
        else:
            image = py_image

        for tokens in plan.commands:
            rc, out, err = _docker_run_tokens(
                image, tokens, sandbox_root=sandbox_root, phase="install"
            )
            if rc != 0:
                return (
                    f"Dependency install failed (rc={rc}):\n"
                    f"{(err or out).strip()[:4000]}"
                )
        return ""

    def _run_validation_suite_docker() -> Tuple[bool, str]:
        test_cmd = _select_test_cmd()
        lint_cmd = _select_lint_cmd()
        typecheck_cmd = _select_typecheck_cmd()

        if not (test_cmd or lint_cmd or typecheck_cmd):
            return True, "No known test/lint/typecheck commands for this repo."

        repo_kind = _detect_repo_kind()
        sandbox_root, _src = _sandbox_copy_repo_for_validation()

        try:
            combined_parts: List[str] = []
            ok = True

            from clogem.safety.docker_validation import normalize_repo_kind_for_docker

            docker_family = normalize_repo_kind_for_docker(repo_kind)
            if docker_family == "node":
                image = (
                    os.environ.get("CLOGEM_DOCKER_NODE_IMAGE", "node:20-slim").strip()
                )
            else:
                image = (
                    os.environ.get("CLOGEM_DOCKER_PY_IMAGE", "python:3.12-slim").strip()
                )

            dep_feedback = _docker_install_deps_if_needed(repo_kind, sandbox_root)
            if dep_feedback.strip():
                ok = False
                combined_parts.append(dep_feedback)

            for cmd, label in (
                (test_cmd, "tests"),
                (lint_cmd, "lint"),
                (typecheck_cmd, "typecheck"),
            ):
                if not cmd:
                    continue
                tokens = _docker_validate_cmd_tokens(cmd, label)
                if not tokens:
                    ok = False
                    combined_parts.append(
                        f"\n--- COMMAND: {label} ---\n$ {cmd}\n"
                        "Rejected by sandbox/allowlist rules."
                    )
                    continue
                rc, out, err = _docker_run_tokens(
                    image, tokens, sandbox_root=sandbox_root
                )
                if rc != 0:
                    ok = False
                combined_parts.append(
                    f"\n--- COMMAND: {label} ---\n$ {cmd}\n"
                    f"rc={rc}\n"
                    f"stdout:\n{(out or '').strip()}\n"
                    f"stderr:\n{(err or '').strip()}\n"
                )

            feedback = "\n".join(combined_parts).strip()
            feedback = _normalize_sandbox_paths(feedback, sandbox_root)
            if len(feedback) > 12000:
                feedback = feedback[:11990] + "\n...[truncated]"
            return ok, feedback or "Validation ran but produced no output."
        finally:
            try:
                shutil.rmtree(sandbox_root, ignore_errors=True)
            except Exception:
                pass

    def _run_validation_suite() -> Tuple[bool, str]:
        """
        Run test + lint + optional typecheck using either:
        - Docker (preferred when explicitly requested)
        - Temp filesystem sandbox (fast, no setup)

        Returns (ok, combined_feedback).
        """
        test_cmd = _select_test_cmd()
        lint_cmd = _select_lint_cmd()
        typecheck_cmd = _select_typecheck_cmd()

        if not (test_cmd or lint_cmd or typecheck_cmd):
            return True, "No known test/lint/typecheck commands for this repo."

        docker_ok = _docker_available()
        if require_docker_for_validation:
            if not docker_ok:
                msg = "Strict sandbox mode requires Docker, which is not available."
                trace_done(
                    "Validation: strict sandbox requested but Docker is unavailable; failing validation."
                )
                print(msg)
                return False, msg
            trace_done("Validation: using Docker backend (strict).")
            return _run_validation_suite_docker()

        if validation_docker_requested and docker_ok:
            trace_done("Validation: using Docker backend (requested).")
            return _run_validation_suite_docker()

        trace_done("Validation: using temp filesystem sandbox backend.")
        sandbox_root, _src = _sandbox_copy_repo_for_validation()
        try:
            combined_parts: List[str] = []
            ok = True

            for cmd, label in (
                (test_cmd, "tests"),
                (lint_cmd, "lint"),
                (typecheck_cmd, "typecheck"),
            ):
                if not cmd:
                    continue
                rc, out, err = _run_local_command_in_cwd(
                    cmd, label=label, cwd=sandbox_root
                )
                if rc != 0:
                    ok = False
                combined_parts.append(
                    f"\n--- COMMAND: {label} ---\n$ {cmd}\n"
                    f"rc={rc}\n"
                    f"stdout:\n{(out or '').strip()}\n"
                    f"stderr:\n{(err or '').strip()}\n"
                )

            feedback = "\n".join(combined_parts).strip()
            feedback = _normalize_sandbox_paths(feedback, sandbox_root)
            if len(feedback) > 12000:
                feedback = feedback[:11990] + "\n...[truncated]"
            return ok, feedback or "Validation ran but produced no output."
        finally:
            try:
                shutil.rmtree(sandbox_root, ignore_errors=True)
            except Exception:
                pass

    # Linux rejects a single argument above 128 KiB; stay well under it for CLIs that only take argv.
    _ARGV_PROMPT_LIMIT = 100_000

    _workspace_trust_cache: dict = {"value": None}

    def _workspace_trusted() -> bool:
        """May the provider CLIs be told to trust this folder? Decided once per session."""
        if _workspace_trust_cache["value"] is not None:
            return bool(_workspace_trust_cache["value"])
        from clogem.state.trust import TrustStore, workspace_trust_decision

        def _ask(root: str) -> bool:
            console.print()
            console.print(
                Text(
                    f"Codex and Gemini will work in {root}. They can read and change files there, and a "
                    "project can ship settings that make them run commands. Only trust folders whose "
                    "contents you trust.",
                    style=MUTED,
                )
            )
            try:
                ans = console.input(Text("Trust this folder? [y/N]: ", style=TITLE)).strip().lower()
            except EOFError:
                ans = ""
            return ans in ("y", "yes")

        try:
            trusted = workspace_trust_decision(
                store=TrustStore(os.path.join(str(_state_dir()), "trust.json")),
                root=workspace.root,
                kind=workspace.kind,
                env=os.environ,
                god_mode=bool(settings.god_mode),
                assume_yes=bool(session.run_auto_yes),
                interactive=sys.stdin.isatty(),
                ask=_ask,
            )
        except OSError:
            logger.debug("Could not read or save the workspace trust decision", exc_info=True)
            trusted = False
        _workspace_trust_cache["value"] = trusted
        return trusted

    _TRUST_HINT = (
        "\nThis folder is not trusted, so Clogem did not tell the provider CLI to trust it. Run Clogem "
        "in a terminal once and answer yes, or set CLOGEM_TRUST_WORKSPACE=1."
    )

    def _codex_argv(prompt: str) -> Tuple[List[str], str]:
        """codex exec with flags that avoid failing outside a git repo / trusted tree.

        Returns (argv, stdin_text): the prompt is read from stdin (`-`), so it never
        appears in the process list and is not limited by the command-line size.
        """
        base = _shlex_split_cmd(os.environ.get("CLOGEM_CODEX_CMD", "").strip()) or ["codex"]
        argv = base + ["exec"]
        # Outside a git repository Codex refuses to run unless told to skip its check; only do
        # that for a folder the user trusts, and never in a restricted folder.
        if workspace.kind == "plain" and _workspace_trusted():
            argv.append("--skip-git-repo-check")
        if auto_permissions.get("granted") and not workspace_restricted:
            argv.extend(codex_permission_args(True))
        wd = os.environ.get("CLOGEM_CODEX_WORKDIR", "").strip()
        if wd:
            argv.extend(["-C", os.path.abspath(wd)])
        cm = models.get("codex")
        if cm:
            argv.extend(["-m", cm])
        argv.append("-")
        return argv, prompt

    def _gemini_argv(prompt: str) -> Tuple[List[str], str]:
        base = _shlex_split_cmd(os.environ.get("CLOGEM_GEMINI_CMD", "").strip()) or ["gemini"]
        argv = list(base)
        if _workspace_trusted() and "--skip-trust" not in argv:
            argv.append("--skip-trust")
        if auto_permissions.get("granted") and not workspace_restricted:
            argv.append("--yolo")
        gm = models.get("gemini")
        if gm:
            argv.extend(["-m", gm])
        # Gemini appends the -p text to what arrives on stdin, so the real prompt
        # goes through stdin and -p only selects headless mode.
        argv.extend(["-p", "Follow the instructions provided on standard input."])
        return argv, prompt

    def _grok_argv(prompt: str) -> List[str]:
        """Headless Grok CLI. Do not pass Codex/Gemini permission flags."""
        base = _shlex_split_cmd(os.environ.get("CLOGEM_GROK_CMD", "").strip()) or ["grok"]
        argv = list(base)
        gm = models.get("grok")
        if gm:
            argv.extend(["-m", gm])
        argv.extend(["-p", prompt])
        return argv

    def _run_proc(args: List[str], cwd: Optional[str] = None):
        """subprocess.run with same optional timeout as Codex/Gemini."""
        kw = {"capture_output": True, "text": True, "env": local_command_env()}
        if cwd is not None:
            kw["cwd"] = cwd
        to = _subprocess_timeout_sec()
        if to is not None:
            kw["timeout"] = to
        try:
            return subprocess.run(args, **kw)
        except subprocess.TimeoutExpired:
            _say(
                f"[clogem] ERROR: subprocess timed out after {to}s "
                f"(set CLOGEM_SUBPROCESS_TIMEOUT_SEC)."
            )
            raise

    async def run_codex(
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = True,
    ) -> Tuple[str, str, int]:
        backend = settings.codex_backend
        sdk_model = (
            models.get("codex")
            or os.environ.get("CLOGEM_CODEX_SDK_MODEL", "").strip()
            or "gpt-4.1-mini"
        )
        timeout = _llm_timeout(status_msg, llm_timeout_sec)

        codex_cmd_parts = (
            _shlex_split_cmd(os.environ.get("CLOGEM_CODEX_CMD", "").strip()) or ["codex"]
        )
        codex_exe = codex_cmd_parts[0] if codex_cmd_parts else "codex"
        codex_cli_available = bool(shutil.which(codex_exe) or os.path.isfile(codex_exe))

        def _run_sdk_sync():
            return openai_generate(prompt, sdk_model, timeout_sec=timeout)

        # In auto mode, prefer Codex CLI when available. This avoids unnecessary
        # SDK initialization/failures in environments that intentionally route
        # through the CLI path (for example integration tests and local wrappers).
        should_try_sdk = backend == "sdk" or (backend == "auto" and not codex_cli_available)

        if should_try_sdk:
            try:
                if settings.stream_output and stream and status_msg:
                    text, err, rc = await _stream_sdk_response(
                        status_msg,
                        "codex",
                        lambda: openai_stream_async(prompt, sdk_model, timeout_sec=timeout),
                    )
                    if rc == 0:
                        return text, "", 0
                    # Streaming failed; fall through to non-streaming SDK path.
                    logger.debug("OpenAI streaming failed; falling back to non-streaming. error=%s", err)

                r = (
                    _run_with_ascii_progress(status_msg, _run_sdk_sync)
                    if status_msg
                    else _run_sdk_sync()
                )
                if r.returncode == 0:
                    _record_tokens("codex", r.text or "")
                    return r.text or "", "", 0
                if backend == "sdk":
                    return "", r.error or "OpenAI SDK call failed.", 1
            except Exception as e:
                if backend == "sdk":
                    return "", str(e), 1

        _argv, _stdin = _codex_argv(prompt)
        stdout, stderr, rc = await run_cmd(
            _argv, status_msg, provider="codex", input_text=_stdin
        )
        combined = (stdout or "") + "\n" + (stderr or "")
        _record_tokens("codex", combined)
        if rc != 0 and "trusted directory" in combined.lower():
            stderr = (stderr or "") + _TRUST_HINT
        return stdout or "", stderr or "", rc

    async def run_gemini(
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = True,
    ) -> Tuple[str, str, int]:
        backend = settings.gemini_backend
        sdk_model = (
            models.get("gemini")
            or os.environ.get("CLOGEM_GEMINI_SDK_MODEL", "").strip()
            or "gemini-2.5-flash"
        )
        timeout = _llm_timeout(status_msg, llm_timeout_sec)

        gemini_cmd_parts = (
            _shlex_split_cmd(os.environ.get("CLOGEM_GEMINI_CMD", "").strip())
            or ["gemini"]
        )
        gemini_exe = gemini_cmd_parts[0] if gemini_cmd_parts else "gemini"
        gemini_cli_available = bool(
            shutil.which(gemini_exe) or os.path.isfile(gemini_exe)
        )

        def _run_sdk_sync():
            return gemini_generate(prompt, sdk_model, timeout_sec=timeout)

        should_try_sdk = backend == "sdk" or (
            backend == "auto" and not gemini_cli_available
        )

        if should_try_sdk:
            try:
                if settings.stream_output and stream and status_msg:
                    text, err, rc = await _stream_sdk_response(
                        status_msg,
                        "gemini",
                        lambda: gemini_stream_async(prompt, sdk_model, timeout_sec=timeout),
                    )
                    if rc == 0:
                        return text, "", 0
                    logger.debug("Gemini streaming failed; falling back to non-streaming. error=%s", err)

                r = (
                    _run_with_ascii_progress(status_msg, _run_sdk_sync)
                    if status_msg
                    else _run_sdk_sync()
                )
                if r.returncode == 0:
                    _record_tokens("gemini", r.text or "")
                    return (r.text or "").strip(), "", 0
                if backend == "sdk":
                    return "", r.error or "Gemini SDK call failed.", 1
            except Exception as e:
                if backend == "sdk":
                    return "", str(e), 1

        _argv, _stdin = _gemini_argv(prompt)
        stdout, stderr, rc = await run_cmd(
            _argv, status_msg, provider="gemini", input_text=_stdin
        )
        combined = (stdout or "") + "\n" + (stderr or "")
        _record_tokens("gemini", combined)
        return (stdout or "").strip(), stderr or "", rc

    async def run_grok(
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = True,
    ) -> Tuple[str, str, int]:
        backend = settings.grok_backend
        sdk_model = (
            models.get("grok")
            or os.environ.get("CLOGEM_GROK_SDK_MODEL", "").strip()
            or "grok-4.7"
        )
        timeout = _llm_timeout(status_msg, llm_timeout_sec)

        grok_cmd_parts = (
            _shlex_split_cmd(os.environ.get("CLOGEM_GROK_CMD", "").strip()) or ["grok"]
        )
        grok_exe = grok_cmd_parts[0] if grok_cmd_parts else "grok"
        grok_cli_available = bool(shutil.which(grok_exe) or os.path.isfile(grok_exe))

        def _run_sdk_sync():
            return grok_generate(prompt, sdk_model, timeout_sec=timeout)

        # auto prefers the CLI when `grok` is installed (browser login / free CLI quota).
        # SDK is the paid XAI_API_KEY path, used when the CLI is missing or backend=sdk.
        _too_big_for_argv = len(prompt.encode("utf-8", errors="replace")) > _ARGV_PROMPT_LIMIT
        should_try_sdk = backend == "sdk" or (
            backend == "auto" and (not grok_cli_available or _too_big_for_argv)
        )

        if should_try_sdk:
            try:
                if settings.stream_output and stream and status_msg:
                    text, err, rc = await _stream_sdk_response(
                        status_msg,
                        "grok",
                        lambda: grok_stream_async(prompt, sdk_model, timeout_sec=timeout),
                    )
                    if rc == 0:
                        return text, "", 0
                    logger.debug("Grok streaming failed; falling back to non-streaming. error=%s", err)

                r = (
                    _run_with_ascii_progress(status_msg, _run_sdk_sync)
                    if status_msg
                    else _run_sdk_sync()
                )
                if r.returncode == 0:
                    _record_tokens("grok", r.text or "")
                    return (r.text or "").strip(), "", 0
                if backend == "sdk":
                    return "", r.error or "Grok SDK call failed.", 1
            except Exception as e:
                if backend == "sdk":
                    return "", str(e), 1

        if len(prompt.encode("utf-8", errors="replace")) > _ARGV_PROMPT_LIMIT:
            return (
                "",
                f"The prompt is too large ({len(prompt) // 1024} KB) for the Grok CLI, which only "
                "accepts it on the command line. Set XAI_API_KEY to use the xAI API, or reduce "
                "the @ attachments.",
                1,
            )
        stdout, stderr, rc = await run_cmd(_grok_argv(prompt), status_msg, provider="grok")
        combined = (stdout or "") + "\n" + (stderr or "")
        _record_tokens("grok", combined)
        return (stdout or "").strip(), stderr or "", rc

    async def run_gemini_grounded(prompt: str, status_msg: str) -> Tuple[str, str, int]:
        """
        Gemini + Google Search grounding (SDK only). Used for narrow real-time turns
        (weather, headlines) — see needs_realtime_web_assist().
        """
        backend = settings.gemini_backend
        sdk_model = (
            models.get("gemini")
            or os.environ.get("CLOGEM_GEMINI_SDK_MODEL", "").strip()
            or "gemini-2.5-flash"
        )
        timeout = _llm_timeout(status_msg, floor=120)

        use_async = settings.async_llm

        async def _run_sdk_async():
            return await gemini_generate_with_google_search_async(
                prompt, sdk_model, timeout_sec=timeout
            )

        def _run_sdk_sync():
            return gemini_generate_with_google_search(
                prompt, sdk_model, timeout_sec=timeout
            )

        if backend == "cli":
            return await run_gemini(
                prompt
                + "\n\n(Note: Live web search requires the Gemini SDK; "
                "set CLOGEM_GEMINI_BACKEND=auto or sdk, not cli.)",
                status_msg,
            )

        if backend in ("auto", "sdk"):
            try:
                if use_async:
                    if status_msg:
                        r = await _run_with_ascii_progress_async(
                            status_msg, _run_sdk_async
                        )
                    else:
                        r = await _run_sdk_async()
                    if r.returncode != 0 and _gemini_error_is_final(r.error or ""):
                        return "", r.error or "No API key was provided.", 1
                    if r.returncode != 0:
                        logger.debug(
                            "Gemini grounded async call failed; retrying with sync SDK path. error=%s",
                            r.error,
                        )
                        r = (
                            _run_with_ascii_progress(status_msg, _run_sdk_sync)
                            if status_msg
                            else _run_sdk_sync()
                        )
                else:
                    r = (
                        _run_with_ascii_progress(status_msg, _run_sdk_sync)
                        if status_msg
                        else _run_sdk_sync()
                    )
                if r.returncode == 0:
                    _record_tokens("gemini", r.text or "")
                    return (r.text or "").strip(), "", 0
                if backend == "sdk":
                    return "", r.error or "Gemini grounded call failed.", 1
            except Exception as e:
                if _gemini_error_is_final(str(e)):
                    return "", str(e), 1
                if use_async:
                    logger.debug(
                        "Gemini grounded async path raised; retrying with sync SDK path",
                        exc_info=True,
                    )
                    try:
                        r = (
                            _run_with_ascii_progress(status_msg, _run_sdk_sync)
                            if status_msg
                            else _run_sdk_sync()
                        )
                        if r.returncode == 0:
                            _record_tokens("gemini", r.text or "")
                            return (r.text or "").strip(), "", 0
                        if backend == "sdk":
                            return "", r.error or "Gemini grounded call failed.", 1
                    except Exception:
                        logger.debug(
                            "Gemini grounded sync fallback also failed",
                            exc_info=True,
                        )
                if backend == "sdk":
                    return "", str(e), 1

        return "", "Gemini grounded call unavailable.", 1

    async def run_claude(
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = True,
    ) -> Tuple[str, str, int]:
        backend = settings.claude_backend
        sdk_model = (
            models.get("claude")
            or os.environ.get("CLOGEM_CLAUDE_SDK_MODEL", "").strip()
            or "claude-sonnet-4-6"
        )
        timeout = _llm_timeout(status_msg, llm_timeout_sec)

        def _run_sdk_sync():
            return claude_generate(prompt, sdk_model, timeout_sec=timeout)

        if backend != "sdk":
            return "", "Claude backend supports SDK only.", 1
        try:
            if settings.stream_output and stream and status_msg:
                text, err, rc = await _stream_sdk_response(
                    status_msg,
                    "claude",
                    lambda: claude_stream_async(prompt, sdk_model, timeout_sec=timeout),
                )
                if rc == 0:
                    return text, "", 0
                logger.debug("Claude streaming failed; falling back to non-streaming. error=%s", err)

            r = (
                _run_with_ascii_progress(status_msg, _run_sdk_sync)
                if status_msg
                else _run_sdk_sync()
            )
            if r.returncode == 0:
                _record_tokens("claude", r.text or "")
                return (r.text or "").strip(), "", 0
            return "", r.error or "Claude SDK call failed.", 1
        except Exception as e:
            return "", str(e), 1

    async def run_role(
        role: str,
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = True,
    ) -> Tuple[str, str, int]:
        provider = role_provider_map.get(role, "codex")
        if provider == "codex":
            return await run_codex(prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream)
        if provider == "gemini":
            return await run_gemini(prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream)
        if provider == "claude":
            return await run_claude(prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream)
        if provider == "grok":
            return await run_grok(prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream)
        return "", f"Unsupported provider for role {role}: {provider}", 1

    async def run_provider(
        provider: str,
        prompt: str,
        status_msg: str,
        *,
        llm_timeout_sec: Optional[int] = None,
        stream: bool = False,
    ) -> Tuple[str, str, int]:
        if provider == "codex":
            return await run_codex(
                prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream
            )
        if provider == "gemini":
            return await run_gemini(
                prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream
            )
        if provider == "claude":
            return await run_claude(
                prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream
            )
        if provider == "grok":
            return await run_grok(
                prompt, status_msg, llm_timeout_sec=llm_timeout_sec, stream=stream
            )
        return "", f"Unsupported research provider: {provider}", 1

    def extract_code(text):
        return artifact_helpers.extract_code(text)

    CODEX_MODE_HINTS = prompt_defs.CODEX_MODE_HINTS
    ASK_MODE_PROMPT = prompt_defs.ASK_MODE_PROMPT
    GEMINI_REVIEW_PROMPT = prompt_defs.GEMINI_REVIEW_PROMPT
    ARCHITECT_SUBTASK_PROMPT = prompt_defs.ARCHITECT_SUBTASK_PROMPT
    INTEGRATION_REVIEW_PROMPT = prompt_defs.INTEGRATION_REVIEW_PROMPT

    _PERSIST_LINE = re.compile(
        r"^PERSIST\s+(note|stack|constraints|decision|preference)\s*:\s*(.+?)\s*$",
        re.I,
    )

    def build_gemini_review_prompt(context_block: str, code_text: str) -> str:
        return prompt_defs.build_gemini_review_prompt(context_block, code_text)

    def _parse_subtasks_json(raw: str) -> List[SubTask]:
        txt = (raw or "").strip()
        if not txt:
            return []
        try:
            data = json.loads(txt)
        except Exception:
            m = re.search(r"```json\s*([\s\S]*?)```", txt, re.I)
            if not m:
                return []
            try:
                data = json.loads((m.group(1) or "").strip())
            except Exception:
                return []
        if not isinstance(data, list):
            return []
        out: List[SubTask] = []
        for i, it in enumerate(data):
            if not isinstance(it, dict):
                continue
            sid = str(it.get("id") or f"team-{i+1}").strip()
            desc = str(it.get("description") or "").strip()
            tf = it.get("target_files") or []
            if not isinstance(tf, list):
                tf = []
            targets = [str(x).strip() for x in tf if str(x).strip()]
            if not sid or not desc:
                continue
            out.append(SubTask(id=sid, description=desc, target_files=targets, status="pending"))
        return out[:4]

    async def run_agent_team(sub_task: SubTask, context: dict) -> str:
        token = _TEAM_KEY_VAR.set(sub_task.id)
        try:
            sub_task.status = "running"
            target_attach = ""
            if sub_task.target_files:
                refs = " ".join(f"@{p}" for p in sub_task.target_files)
                _, target_attach = expand_at_mentions(refs)
            sub_auto_ctx, sub_sym_ctx = build_context_blocks(
                task=" ".join(f"@{p}" for p in sub_task.target_files),
                task_clean=sub_task.description,
                repo_root=_repo_root(),
                mention_pattern=_AT_MENTION,
                resolve_mention_path=_resolve_mention_path,
                mention_roots_list=_mention_roots_list,
                path_allowed_for_mention=_path_allowed_for_mention,
            )
            draft_prompt = (
                f"{context['mem_block']}{target_attach}{sub_auto_ctx}{sub_sym_ctx}"
                f"{context['frontend_rules']}{context['mode_hint']}{CODEX_RULES}{CODEX_PATCH_RULES}\n\n"
                f"TASK:\n{sub_task.description}\n"
            )
            raw, derr, drc = await run_role(
                "coder", draft_prompt, f"Team {sub_task.id}: Coder draft..."
            )
            if drc != 0:
                sub_task.status = "failed"
                return f"### {sub_task.id}\n[codex draft failed]\n{(derr or '')[:500]}"

            review_prompt = build_gemini_review_prompt(
                f"{context['mem_block']}{target_attach}{context['mode_hint']}{GEMINI_RULES}",
                raw,
            )
            rev, rerr, rrc = await run_role(
                "reviewer", review_prompt, f"Team {sub_task.id}: Reviewer feedback..."
            )
            if rrc != 0:
                rev = f"(review unavailable: {(rerr or '')[:300]})"
            improve_prompt = f"""
{context['mem_block']}{target_attach}{context['frontend_rules']}{context['mode_hint']}{CODEX_RULES}{CODEX_PATCH_RULES}

TASK:
{sub_task.description}

You wrote:
{raw}

Feedback:
{rev}

Return project edits as:
- unified diff blocks for existing files
- FILE: blocks for new files
"""
            improved, ierr, irc = await run_role(
                "coder", improve_prompt, f"Team {sub_task.id}: Coder improve..."
            )
            if irc != 0:
                sub_task.status = "failed"
                return f"### {sub_task.id}\n[codex improve failed]\n{(ierr or '')[:500]}"
            sub_task.status = "done"
            return f"### {sub_task.id}\n{improved.strip()}\n"
        finally:
            _TEAM_KEY_VAR.reset(token)

    async def run_visual_ui_review(task_text: str) -> Optional[str]:
        enabled = (
            os.environ.get("CLOGEM_VISUAL_REVIEW", "1").strip().lower()
            not in ("0", "false", "no", "off", "disabled")
        )
        if not enabled:
            return None
        import tempfile

        _shot_dir = tempfile.mkdtemp(prefix="clogem-visual-")
        screenshot_path = os.path.join(_shot_dir, "visual_review.png")
        try:
            return await _run_visual_review_capture(task_text, screenshot_path)
        finally:
            shutil.rmtree(_shot_dir, ignore_errors=True)

    async def _run_visual_review_capture(task_text: str, screenshot_path: str) -> Optional[str]:
        ok, err = capture_frontend_screenshot(_repo_root(), screenshot_path)
        if not ok:
            trace_done(f"Visual review skipped: {err}")
            return None
        model = (
            models.get("gemini")
            or os.environ.get("CLOGEM_VISUAL_REVIEW_MODEL", "").strip()
            or "gemini-2.5-pro"
        )
        timeout = _subprocess_timeout_sec() or 60
        prompt = (
            "You are a strict UI reviewer. Analyze this screenshot for layout/UI defects only: "
            "overlapping elements, clipping, broken spacing, alignment issues, unreadable contrast, "
            "mobile/desktop responsiveness hints, and visual regressions. "
            "Return concise actionable fixes for HTML/CSS/JS."
            f"\n\nTask intent:\n{task_text}"
        )
        use_async = (
            os.environ.get("CLOGEM_ASYNC_LLM", "1").strip().lower()
            not in ("0", "false", "no", "off", "disabled")
        )
        if use_async:
            vr = await gemini_generate_with_image_async(
                prompt, model, screenshot_path, timeout_sec=timeout
            )
        else:
            vr = gemini_generate_with_image(
                prompt, model, screenshot_path, timeout_sec=timeout
            )
        try:
            if os.path.isfile(screenshot_path):
                os.remove(screenshot_path)
        except Exception:
            pass
        if vr.returncode != 0:
            trace_done("Visual review failed; continuing without image-based feedback.")
            return None
        return (vr.text or "").strip() or None

    def runtime_clogem_commands_capabilities_block() -> str:
        """
        Helps chat/router explain what features exist and how to access them,
        without guessing extra tools.
        """
        allow_local = os.environ.get("CLOGEM_ALLOW_LOCAL_COMMANDS", "").strip()
        allow_local_hint = (
            "auto-granted"
            if allow_local
            else "requires an interactive permission prompt"
        )
        return (
            "\n\n## What you can do in this session\n"
            "A message with no slash command is a conversation. It does not write project files.\n"
            "- `/build <task>`: the only way to run the implementation pipeline and write project files.\n"
            "- `/ask <question>`: conversation, same as a plain message.\n"
            "- `/plan <task>`: write or update a plan. `/plan show` and `/plan clear` read or remove it. A plan does not edit the project.\n"
            "- `/debug <task>`: talk through a bug. It does not edit the repo.\n"
            "- `/agent <task>`: multi-step coding advice. It does not edit the repo.\n"
            "- `/research <question>`: each available model researches at the same time; you then compile one answer. `@` files stay source-only.\n"
            "- `/pdf`: generate a PDF from provided text (plain text; requires `reportlab`).\n"
            "- `@path`: include a file, PDF, or folder in the reply or in `/build`. `@Symbol` uses ctags when it is installed.\n"
            "- `/codex/model`, `/gemini/model`, `/claude/model`, `/grok/model`: show or set that model's id.\n"
            "- `/roles`: show which provider handles orchestrator, planner, coder, reviewer, and summariser. `/roles/<role>/<provider>` changes one.\n"
            "- `/config`: show the effective runtime settings.\n"
            "- `/repo/info`: git status, branch, and last commit.\n"
            "- `/test`, `/lint`, `/run <cmd>`: local checks. Permission gate: "
            f"{allow_local_hint}.\n"
            "- `/github/info <url|owner/repo>` and `/github/clone <url|owner/repo> [dest]`.\n"
            "- `/mcp/plugins`, `/mcp/trust <plugin>`, `/mcp/tools <plugin>`, `/mcp/call <plugin> <tool> [json]`.\n"
            "- `/rag/search <query>`: semantic repo search when the vector index is available.\n"
            "- `/exit`: leave the session.\n"
            "You remember corrections in this project's memory and follow them on later turns.\n"
        )

    # (command, right-column description) — Codex-style two-column completion menu
    _SLASH_COMMANDS_META: Tuple[Tuple[str, str], ...] = (
        ("/build", "Run the full implementation pipeline and write project files"),
        ("/plan", "Write or update a plan; does not build unless you use /build"),
        ("/debug", "Talk through a bug; does not edit the repo"),
        ("/agent", "Multi-step coding advice; does not edit the repo"),
        ("/ask", "Chat only — no build pipeline this turn"),
        (
            "/research",
            "Research mode: web-grounded (no @) or source-only from @ files; no build loop",
        ),
        ("/exit", "Exit clogem"),
        ("/pdf", "Generate a PDF from provided text (plain text layout)"),
        ("/codex/model", "Show or set Codex LLM (draft + improve)"),
        ("/gemini/model", "Show or set Gemini LLM (review + summary)"),
        ("/claude/model", "Show or set Claude LLM (SDK only)"),
        ("/grok/model", "Show or set Grok LLM (CLI or SDK)"),
        ("/roles", "Show active role->provider mapping"),
        ("/config", "Show effective runtime config values"),
        ("/roles/<role>/<provider>", "Set role provider inline (e.g. /roles/orchestrator/claude)"),
        ("/repo/info", "Show repo info (git status, branch, last commit)"),
        ("/test", "Run project tests (best-effort; Python or Node)"),
        ("/lint", "Run project lint (best-effort; Python or Node)"),
        ("/run", "Run a local command (permission + allowlist enforced)"),
        ("/github/info", "Inspect public GitHub repository details"),
        ("/github/clone", "Clone a GitHub repo into current directory"),
        ("/mcp/plugins", "List configured MCP plugins"),
        ("/memory", "Show, forget or clear what Clogem remembers"),
        ("/permissions", "Show or change the remembered permission answers"),
        ("/mcp/trust", "Trust an MCP plugin after checking its command"),
        ("/mcp/tools", "List tools from an MCP plugin"),
        ("/mcp/call", "Call a tool on an MCP plugin"),
        ("/rag/search", "Semantic search across full repo index"),
    )
    _MAX_AT_COMPLETIONS = 500

    def _truncate_meta(s: str, max_len: int = 72) -> str:
        s = (s or "").strip()
        if len(s) <= max_len:
            return s
        return s[: max_len - 1] + "…"

    def _slash_task_prefix(text_before_cursor: str) -> Optional[str]:
        """Return current first-word slash token (e.g. '/build'), '' for empty line, or None."""
        if "\n" in text_before_cursor:
            return None
        t = text_before_cursor
        if not t.strip():
            return ""
        if t.endswith(" "):
            return None
        if len(t.split()) > 1:
            return None
        w = t.strip()
        if not w.startswith("/"):
            return None
        return w

    def _at_mention_segment(text_before_cursor: str) -> Optional[Tuple[int, str, bool]]:
        """Return (index after @, partial path, quoted) for completion, or None."""
        if "\n" in text_before_cursor:
            return None
        i = text_before_cursor.rfind("@")
        if i < 0:
            return None
        seg = text_before_cursor[i + 1 :]
        if seg.startswith('"'):
            m = re.match(r'^"([^"]*)$', seg)
            if m:
                return (i + 1, m.group(1), True)
            return None
        if " " in seg:
            return None
        return (i + 1, seg, False)

    def _complete_path_from_root(root: str, partial: str) -> List[str]:
        """Relative paths under root using forward slashes; partial is a path fragment."""
        try:
            root = os.path.realpath(root)
        except OSError:
            return []
        if not os.path.isdir(root):
            return []
        partial = partial.replace("\\", "/").rstrip("/")
        if not partial:
            out: List[str] = []
            try:
                entries = sorted(os.listdir(root))
            except OSError:
                return []
            for e in entries:
                if e.startswith("."):
                    continue
                full = os.path.join(root, e)
                rel = e
                if os.path.isdir(full):
                    rel += "/"
                out.append(rel)
            return out
        parent_rel = os.path.dirname(partial).replace("\\", "/")
        if parent_rel == ".":
            parent_rel = ""
        prefix = os.path.basename(partial)
        d = os.path.join(root, parent_rel) if parent_rel else root
        if not os.path.isdir(d):
            return []
        out = []
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            return []
        for e in entries:
            if e.startswith("."):
                continue
            if prefix:
                out_prefix = e.startswith(prefix)
                if out_prefix:
                    full = os.path.join(d, e)
                    if parent_rel:
                        rel = f"{parent_rel}/{e}".replace("\\", "/")
                    else:
                        rel = e
                    if os.path.isdir(full):
                        rel += "/"
                    out.append(rel)
                    continue

                # Fuzzy fallback only when prefix matching produces nothing.
                fuzzy_enabled = (
                    os.environ.get("CLOGEM_FUZZY_AT_COMPLETIONS", "1").strip().lower()
                    not in ("0", "false", "no", "off", "disabled")
                )
                if fuzzy_enabled:
                    def _fuzzy_score(needle: str, hay: str) -> int:
                        n = (needle or "").lower()
                        h = (hay or "").lower()
                        if not n or not h:
                            return 0
                        i = 0
                        score = 0
                        streak = 0
                        for ch in h:
                            if i < len(n) and ch == n[i]:
                                i += 1
                                streak += 1
                                score += 10 * streak
                            else:
                                streak = 0
                        return score if i == len(n) else 0

                    score = _fuzzy_score(prefix, e)
                    if score > 0:
                        # Insert into a temporary list with score.
                        # We'll sort later if prefix matches were empty.
                        if "_fuzzy" not in locals():
                            _fuzzy: List[Tuple[int, str]] = []
                        full = os.path.join(d, e)
                        if parent_rel:
                            rel = f"{parent_rel}/{e}".replace("\\", "/")
                        else:
                            rel = e
                        if os.path.isdir(full):
                            rel += "/"
                        _fuzzy.append((score, rel))
                continue

            full = os.path.join(d, e)
            if parent_rel:
                rel = f"{parent_rel}/{e}".replace("\\", "/")
            else:
                rel = e
            if os.path.isdir(full):
                rel += "/"
            out.append(rel)

        if out:
            return out

        # Prefix match empty: apply fuzzy candidates.
        fuzzy = locals().get("_fuzzy") or []
        if not fuzzy:
            return []
        fuzzy.sort(key=lambda x: -x[0])
        return [rel for _score, rel in fuzzy[:_MAX_AT_COMPLETIONS]]

    def _complete_rel_paths_under_roots(partial: str) -> List[str]:
        merged: set[str] = set()
        for r in _mention_roots_list():
            for rel in _complete_path_from_root(r, partial):
                merged.add(rel)
        return sorted(merged)

    task_prompt_session = None
    _cli_subcommand = getattr(_args, "subcommand", None)
    if (
        _cli_subcommand != "run"
        and PromptSession is not None
        and Completer is not None
        and sys.stdin.isatty()
    ):

        # Per-item styles stack with class:completion-menu.* (see prompt_toolkit layout/menus.py).
        _CMP = "fg:#ece8e3"
        _CMP_SEL = "fg:#1c1917 bg:#c47a6e bold noreverse"

        repo_root_for_symbols = _repo_root()
        symbol_index_box = {"idx": None}
        symbols_completion_enabled = (
            os.environ.get("CLOGEM_SYMBOL_COMPLETIONS", "1").strip().lower()
            not in ("0", "false", "no", "off", "disabled")
        )

        class ClogemCompleter(Completer):
            def get_completions(self, document, complete_event):
                from prompt_toolkit.completion import Completion

                before = document.text_before_cursor
                info = _at_mention_segment(before)
                if info is not None:
                    start_i, partial, quoted = info
                    seg_replace = before[start_i:]
                    rels = _complete_rel_paths_under_roots(partial)
                    for rel in rels[:_MAX_AT_COMPLETIONS]:
                        if quoted:
                            text = '"' + rel + '"'
                            disp = "FILE " + text
                        else:
                            text = rel
                            disp = "FILE " + rel
                        if rel.endswith("/"):
                            meta = "File — directory listing in BUILD prompts"
                        else:
                            meta = "File — contents inlined in BUILD prompts"
                        yield Completion(
                            text,
                            start_position=-len(seg_replace),
                            display=disp,
                            display_meta=_truncate_meta(meta),
                            style=_CMP,
                            selected_style=_CMP_SEL,
                        )

                    # Symbol completion (ctags/universal-ctags) in addition to @path.
                    # Only attempt when the partial is "symbol-like" (no path separators).
                    if (
                        symbols_completion_enabled
                        and partial
                        and "/" not in partial
                        and "\\" not in partial
                        and not partial.startswith(".")
                    ):
                        try:
                            from clogem.context.symbols import SymbolIndex

                            if symbol_index_box["idx"] is None:
                                symbol_index_box["idx"] = SymbolIndex(
                                    repo_root_for_symbols
                                )

                            idx = symbol_index_box["idx"]
                            sym_tags = idx.symbols_starting_with(
                                partial, limit=_MAX_AT_COMPLETIONS
                            )
                            fuzzy_symbols = (
                                os.environ.get("CLOGEM_FUZZY_SYMBOL_COMPLETIONS", "1")
                                .strip()
                                .lower()
                                not in ("0", "false", "no", "off", "disabled")
                            )
                            if fuzzy_symbols and not sym_tags:
                                sym_tags = idx.symbols_fuzzy_search(
                                    partial, limit=_MAX_AT_COMPLETIONS
                                )
                            for tag in sym_tags:
                                sym = tag.name
                                text = '"' + sym + '"' if quoted else sym
                                disp = "SYM " + sym
                                try:
                                    relp = os.path.relpath(tag.path, _repo_root())
                                except ValueError:
                                    relp = tag.path
                                kind = (tag.kind or "symbol").strip() or "symbol"
                                meta = f"{kind} — {relp}"
                                yield Completion(
                                    text,
                                    start_position=-len(seg_replace),
                                    display=disp,
                                    display_meta=_truncate_meta(meta),
                                    style=_CMP,
                                    selected_style=_CMP_SEL,
                                )
                        except Exception:
                            pass

                    return

                sp = _slash_task_prefix(before)
                if sp is None:
                    return
                if sp == "" and not before.strip():
                    for cmd, desc in _SLASH_COMMANDS_META:
                        yield Completion(
                            cmd,
                            start_position=0,
                            display=cmd,
                            display_meta=_truncate_meta(desc),
                            style=_CMP,
                            selected_style=_CMP_SEL,
                        )
                    return
                slash_start = before.find("/")
                if slash_start < 0:
                    return
                replace_len = len(before) - slash_start
                for cmd, desc in _SLASH_COMMANDS_META:
                    if sp and not cmd.startswith(sp):
                        continue
                    yield Completion(
                        cmd,
                        start_position=-replace_len,
                        display=cmd,
                        display_meta=_truncate_meta(desc),
                        style=_CMP,
                        selected_style=_CMP_SEL,
                    )

        # Defaults use light grey (#bbbbbb) + `reverse` on selection — override fully for a dark Codex-like menu.
        _completion_style = (
            Style.from_dict(
                {
                    "completion-menu": "bg:#141210 #ece8e3",
                    "completion-menu.completion": "noreverse",
                    "completion-menu.completion.current": "noreverse",
                    "completion-menu.meta.completion": "noreverse",
                    "completion-menu.meta.completion.current": "noreverse",
                    "completion-toolbar": "bg:#1c1917 #9a948c",
                    "completion-toolbar.completion": "fg:#ece8e3",
                    "completion-toolbar.completion.current": "fg:#1c1917 bg:#c47a6e",
                }
            )
            if Style is not None
            else None
        )

        _cd = None
        if ColorDepth is not None and (
            os.environ.get("CLOGEM_NO_TRUE_COLOR", "").strip().lower()
            not in ("1", "true", "yes")
        ):
            _cd = ColorDepth.TRUE_COLOR

        _task_prompt_keys = KeyBindings()

        @_task_prompt_keys.add("enter")
        def _enter_handler(event):
            """
            Enter submits; Shift+Enter inserts a newline.

            Note: prompt_toolkit may map Shift+Enter to the same key as Enter.
            We disambiguate using event.data, where terminals typically send
            the ANSI sequence "\x1b[27;2;13~" for Shift+Enter.
            """
            d = event.data or ""
            if "27;2;13" in d or "\x1b[27;2;13" in d:
                event.current_buffer.insert_text("\n")
                return
            # When the completion menu is open, Enter should accept the selected
            # completion (not submit the full prompt).
            try:
                cs = event.current_buffer.complete_state
                if cs and cs.current_completion is not None:
                    event.current_buffer.apply_completion(cs.current_completion)
                    return
            except Exception:
                pass
            event.current_buffer.validate_and_handle()

        @_task_prompt_keys.add("s-tab")
        def _shift_tab_handler(event):
            # Shift+Tab cycles completions backwards (command/path dropdown).
            try:
                event.current_buffer.complete_previous()
            except Exception:
                pass

        try:
            task_prompt_session = PromptSession(
                completer=ClogemCompleter(),
                history=InMemoryHistory(),
                multiline=True,
                complete_while_typing=True,
                complete_style=CompleteStyle.COLUMN,
                style=_completion_style,
                color_depth=_cd,
                reserve_space_for_menu=14,
                prompt_continuation="  │   ",
                bottom_toolbar=input_outline()[2],
                key_bindings=_task_prompt_keys,
            )
        except Exception:
            # No TTY / headless CI (e.g. Windows runners): fall back to console.input
            logger.debug("PromptSession unavailable; using plain input", exc_info=True)
            task_prompt_session = None

    async def read_task_line(prompt: str = "") -> str:
        if task_prompt_session is not None:
            try:
                if prompt:
                    shown = prompt
                    continuation = "  │   "
                    toolbar = None
                else:
                    shown, continuation, toolbar = input_outline()
                return (
                    await task_prompt_session.prompt_async(
                        shown,
                        set_exception_handler=False,
                        prompt_continuation=continuation,
                        bottom_toolbar=toolbar,
                    )
                ).strip()
            except (EOFError, KeyboardInterrupt):
                raise
        if prompt:
            prompt_label = Text(prompt, style="#9a948c")
        else:
            prompt_label = Text("  › ", style="#c47a6e")
        return (await asyncio.to_thread(console.input, prompt_label)).strip()

    def extract_persist_directives(text: str):
        """Strip PERSIST lines from model text; return (visible_reply, [(kind, value), ...])."""
        out_lines = []
        persists = []
        for line in text.splitlines():
            m = _PERSIST_LINE.match(line.strip())
            if m:
                kind, val = m.group(1).lower(), m.group(2).strip()
                if val:
                    persists.append((kind, val))
            else:
                out_lines.append(line)
        visible = "\n".join(out_lines).strip()
        return visible, persists

    def _confirm_memory(kind: str, val: str) -> bool:
        try:
            ans = console.input(
                Text(f"Remember this {kind}? \"{val[:200]}\" [y/N]: ", style=TITLE)
            ).strip().lower()
        except EOFError:
            return False
        return ans in ("y", "yes")

    def apply_persist_directives(mem, persists) -> bool:
        """Save model-suggested memory only after the user agrees. Returns whether memory changed."""
        if not persists:
            return False
        from clogem.state.memory import select_persists

        accepted, declined = select_persists(
            persists,
            interactive=sys.stdin.isatty(),
            ask=_confirm_memory,
            auto=os.environ.get("CLOGEM_MEMORY_AUTO", "").strip().lower() in ("1", "true", "yes", "on"),
        )
        if declined:
            console.print(
                Text(
                    f"Not saved to memory: {declined} suggestion(s) from the model need your approval "
                    "(run in a terminal, or set CLOGEM_MEMORY_AUTO=1).",
                    style=MUTED,
                ),
                soft_wrap=True,
            )
        if not accepted:
            return False
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        def _apply(m: dict) -> None:
            for kind, val in accepted:
                if kind == "note":
                    prev = (m.get("notes") or "").strip()
                    m["notes"] = (prev + "\n" + val).strip() if prev else val
                elif kind == "stack":
                    m.setdefault("stack", []).append(val)
                elif kind == "constraints":
                    m.setdefault("constraints", []).append(val)
                elif kind == "decision":
                    m.setdefault("decisions", []).append({"date": now, "text": val})
                elif kind == "preference":
                    m.setdefault("preferences", []).append(val)

        fresh = memory_store.update(_apply)
        mem.clear()
        mem.update(fresh)
        return True

    def _confirm_clear(question: str) -> bool:
        if not sys.stdin.isatty():
            console.print(Text("Clearing memory needs a terminal to confirm.", style=LOG_WARN))
            return False
        try:
            return console.input(Text(f"{question} [y/N]: ", style=TITLE)).strip().lower() in ("y", "yes")
        except EOFError:
            return False

    def _permissions_handler(task: str) -> bool:
        from clogem.core.config_loader import set_user_config_value
        from clogem.services.permissions import normalize

        words = task.strip().split()
        if not words or words[0].lower() != "/permissions":
            return False
        rest = [w.lower() for w in words[1:]]
        which = "auto_permissions"
        label = "Codex/Gemini auto-approval"
        if rest and rest[0] == "local":
            which, label, rest = "local_commands", "Local commands", rest[1:]
        current = normalize(_saved_permissions[which]) or "not answered yet (asked on first use)"
        if not rest:
            console.print(Text(f"{label}: {current}", style=MUTED))
            console.print(
                Text(
                    "Change it with: /permissions yes|no|ask   or   /permissions local yes|no|ask",
                    style=MUTED,
                )
            )
            return True
        value = normalize(rest[0])
        if len(rest) != 1 or value not in ("yes", "no", "ask"):
            console.print(Text("Usage: /permissions [local] yes|no|ask", style=LOG_WARN))
            return True
        path = set_user_config_value(which, value)
        _saved_permissions[which] = value
        state = auto_permissions if which == "auto_permissions" else run_permissions
        state["granted"] = True if value == "yes" else False if value == "no" else None
        console.print(Text(f"{label}: {value} (saved in {path})", style=LOG_OK), soft_wrap=True)
        if which == "auto_permissions" and value == "yes" and not _workspace_trusted():
            console.print(
                Text(
                    "This folder is not trusted, so a saved yes will not apply to it in later sessions.",
                    style=LOG_WARN,
                ),
                soft_wrap=True,
            )
        return True

    def _memory_handler(task: str) -> bool:
        from clogem.services.memory_commands import handle_memory_command

        return handle_memory_command(
            task,
            project_store=memory_store,
            global_store=global_memory_store,
            console=console,
            Text=Text,
            MUTED=MUTED,
            LOG_WARN=LOG_WARN,
            LOG_OK=LOG_OK,
            confirm=_confirm_clear,
        )

    MEMORY_EXTRACT_SESSION = prompt_defs.MEMORY_EXTRACT_SESSION
    MEMORY_EXTRACT_PROJECT = prompt_defs.MEMORY_EXTRACT_PROJECT

    def auto_memory_from_text(mem, raw: str) -> None:
        """Parse PERSIST lines from model output; ignore NONE-only responses."""
        stripped = raw.strip()
        if not stripped or re.match(r"^NONE\s*$", stripped, re.I):
            return
        _, persists = extract_persist_directives(raw)
        if persists:
            apply_persist_directives(mem, persists)

    async def auto_memory_after_code_session(mem, task: str, summary: str) -> None:
        t = redact_text(task.replace("__", "")[:6000])
        s = redact_text(summary.replace("__", "")[:12000])
        prompt = (
            MEMORY_EXTRACT_SESSION.replace("__TASK__", t).replace("__SUMMARY__", s)
        )
        _say(
            "[clogem] Saving session memory (extra Codex call) — "
            "you will see START/DONE lines below; this is not stuck."
        )
        out, _err, rc = await run_role(
            "orchestrator",
            prompt,
            "Orchestrator: updating persistent context...",
        )
        if rc != 0:
            console.print(
                Text(
                    f"[clogem] Session memory update skipped (Codex exit {rc}).",
                    style=LOG_WARN,
                )
            )
        else:
            auto_memory_from_text(mem, out)
        _say("[clogem] Session memory step finished.")

    async def auto_memory_after_project_session(mem, task: str, file_names: str) -> None:
        t = redact_text(task.replace("__", "")[:6000])
        f = redact_text(file_names.replace("__", "")[:4000])
        prompt = MEMORY_EXTRACT_PROJECT.replace("__TASK__", t).replace("__FILES__", f)
        _say(
            "[clogem] Saving session memory (extra Codex call) — "
            "wait for DONE before the next prompt."
        )
        out, _err, rc = await run_role(
            "orchestrator",
            prompt,
            "Orchestrator: updating persistent context...",
        )
        if rc != 0:
            console.print(
                Text(
                    f"[clogem] Session memory update skipped (Codex exit {rc}).",
                    style=LOG_WARN,
                )
            )
        else:
            auto_memory_from_text(mem, out)
        _say("[clogem] Session memory step finished.")

    def extract_files(text):
        return artifact_helpers.extract_files(text)

    def extract_unified_diff(text: str) -> str:
        return artifact_helpers.extract_unified_diff(text)

    def write_files(files, unified_diff_text: str = "") -> Dict[str, str]:
        """
        Safe writer for model outputs (FILE: blocks and unified diffs):
        plan -> review/approval -> atomic apply.
        Returns {written_relative_path: content}.
        """
        from clogem.safety.write_review import approval_mode_from_env, review_and_decide
        from clogem.safety.write_safety import apply_planned_writes, plan_writes

        repo_root = _repo_root()
        plan = plan_writes(repo_root, files, unified_diff_text)
        for err in plan.errors:
            console.print(Text(f"[clogem] Patch warning: {err}", style=LOG_WARN))

        dry_run = (
            os.environ.get("CLOGEM_WRITE_DRY_RUN", "").strip().lower()
            in ("1", "true", "yes", "on")
        )
        if dry_run:
            console.print(Text("[clogem] Dry-run mode: no files were written.", style=LOG_WARN))
            for it in plan.items:
                if it.kind != "blocked":
                    _say(f"  [dry-run] {it.rel}")
            return {}

        def _input_fn(prompt: str) -> str:
            try:
                return input(prompt)
            except EOFError:
                return ""

        def _review_say(msg: str) -> None:
            warn = any(k in msg for k in ("PROTECTED", "protected", "skipp", "Blocked", "blocked"))
            console.print(Text(msg, style=LOG_WARN if warn else MUTED))

        approved, _skipped = review_and_decide(
            plan,
            repo_root=repo_root,
            interactive=sys.stdin.isatty(),
            assume_yes=bool(session.run_auto_yes),
            god_mode=bool(settings.god_mode),
            approval_mode=approval_mode_from_env(os.environ.get("CLOGEM_WRITE_APPROVAL")),
            session_state=write_approval_state,
            input_fn=_input_fn,
            say=_review_say,
        )
        written, errors = apply_planned_writes(repo_root, approved)
        for err in errors:
            console.print(Text(f"[clogem] Write warning: {err}", style=LOG_WARN))
        source_by_rel = {it.rel: it.source for it in approved}
        for rel in written:
            verb = "patched" if source_by_rel.get(rel) == "diff" else "wrote"
            _say(f"  [ok] {verb} {rel}")
        if written:
            session.record_written(list(written.keys()))
        return written

    def _pick_entry(paths: List[str], preferred_basenames: List[str]) -> str:
        return artifact_helpers.pick_entry(paths, preferred_basenames)

    def run_written_artifacts(files: dict) -> None:
        """Run by extension (internal only): .py, .js, then open .html — generic UI copy."""
        paths = artifact_helpers.resolve_written_paths(_repo_root(), [p for p in files])
        if not paths:
            return

        # Gate artifact execution behind the same permission as /run, /test, /lint.
        ensure_run_permissions()
        if not run_permissions.get("granted"):
            console.print(
                Text(
                    "[clogem] Skipping auto-run of generated artifacts (local command execution denied).",
                    style=LOG_WARN,
                )
            )
            return

        py_paths = [p for p in paths if p.lower().endswith(".py")]
        js_paths = [
            p
            for p in paths
            if p.lower().endswith(".js") or p.lower().endswith(".mjs")
        ]
        html_paths = [
            p
            for p in paths
            if p.lower().endswith(".html") or p.lower().endswith(".htm")
        ]

        # Model-written code only runs with explicit consent: an interactive yes for this
        # exact command, or --yes / god mode / CLOGEM_ALLOW_AUTORUN=1 for unattended runs.
        _autorun_skipped_note = {"shown": False}

        def _autorun_ok(label: str) -> bool:
            if (
                settings.god_mode
                or session.run_auto_yes
                or os.environ.get("CLOGEM_ALLOW_AUTORUN", "").strip().lower()
                in ("1", "true", "yes", "on")
            ):
                return True
            if sys.stdin.isatty():
                ans = console.input(
                    Text(f"Run generated code: {label}? [y/N]: ", style=TITLE)
                ).strip().lower()
                return ans in ("y", "yes")
            if not _autorun_skipped_note["shown"]:
                _autorun_skipped_note["shown"] = True
                console.print(
                    Text(
                        "[clogem] Not running generated code: there is no terminal to confirm it. "
                        "Run it yourself, or pass --yes or --god-mode, or set CLOGEM_ALLOW_AUTORUN=1.",
                        style=LOG_WARN,
                    )
                )
            return False

        # Python before Node before browser (server / CLI before preview).
        if py_paths:
            target = _pick_entry(
                py_paths,
                ["main.py", "app.py", "run.py", "server.py", "script.py"],
            )
            abs_p = os.path.abspath(target)
            work = os.path.dirname(abs_p) or os.getcwd()
            if not _autorun_ok(f"python {os.path.relpath(abs_p, _repo_root())}"):
                py_paths = []
        if py_paths:
            proc = _run_with_ascii_progress(
                "run python script",
                lambda: _run_proc([sys.executable, abs_p], cwd=work),
            )
            if proc.stdout and proc.stdout.strip():
                console.print(Text(proc.stdout.rstrip(), style=DIM))
            if proc.returncode != 0 and proc.stderr and proc.stderr.strip():
                console.print(Text(proc.stderr.rstrip(), style=MUTED))

        if js_paths:
            node = shutil.which("node")
            if node:
                target = _pick_entry(
                    js_paths,
                    ["index.js", "main.js", "server.js", "app.js"],
                )
                abs_p = os.path.abspath(target)
                work = os.path.dirname(abs_p) or os.getcwd()
                if _autorun_ok(f"node {os.path.relpath(abs_p, _repo_root())}"):
                    proc = _run_with_ascii_progress(
                        "run node script",
                        lambda: _run_proc([node, abs_p], cwd=work),
                    )
                    if proc.stdout and proc.stdout.strip():
                        console.print(Text(proc.stdout.rstrip(), style=DIM))
                    if proc.returncode != 0 and proc.stderr and proc.stderr.strip():
                        console.print(Text(proc.stderr.rstrip(), style=MUTED))

        if html_paths:
            target = _pick_entry(html_paths, ["index.html", "main.html"])
            abs_p = os.path.abspath(target)
            uri = Path(abs_p).as_uri()
            if _autorun_ok(f"open {os.path.relpath(abs_p, _repo_root())} in your browser"):
                _run_with_ascii_progress(
                    "open browser",
                    lambda: webbrowser.open(uri),
                )

    def get_diff(old, new):
        return artifact_helpers.get_diff(old, new)

    # ---------- load rules (once per process) ----------

    with open(os.path.join(AI_PATH, "CODEX.md"), encoding="utf-8") as f:
        CODEX_RULES = f.read()

    CODEX_PATCH_RULES = prompt_defs.CODEX_PATCH_RULES

    with open(os.path.join(AI_PATH, "GEMINI.md"), encoding="utf-8") as f:
        GEMINI_RULES = f.read()

    try:
        with open(os.path.join(AI_PATH, "FRONTEND.md"), encoding="utf-8") as f:
            FRONTEND_RULES = f.read()
    except OSError:
        FRONTEND_RULES = ""

    from clogem.state.turn_trace import begin_turn as _begin_turn, end_turn as _end_turn, stage as _stage, write_last_turn as _write_last_turn
    from clogem.services.commands import handle_async_pipeline_command as _handle_async_commands
    from clogem.services.task_pipelines import run_task_pipelines as _run_task_pipelines
    from clogem.services.ci_fix_pipeline import fetch_ci_logs as _fetch_ci_logs
    from clogem.context.mcp_context import gather_mcp_context as _gather_mcp_context
    from clogem.services.plan_pipeline import read_plan_block as _read_plan_block

    # --- Resume picker (shared by `clogem resume` and `/resume` command) ---

    def _run_resume_picker(journal, *, console, Text, Rule, MUTED, TITLE, BORDER) -> Optional[str]:
        """
        Show recent sessions and let the user pick one.
        Returns the formatted resume context string or None if the user skips.
        """
        import datetime

        sessions = journal.load_recent(n=10)
        if not sessions:
            console.print(Text("No previous sessions found.", style=MUTED))
            return None

        console.print()
        console.print(Rule("[bold]Resume a previous session[/bold]", style=BORDER))
        console.print()
        for i, rec in enumerate(sessions, 1):
            when = ""
            if rec.started_at:
                dt = datetime.datetime.fromtimestamp(rec.started_at)
                when = dt.strftime("%Y-%m-%d %H:%M")
            preview = rec.task_summary(max_tasks=2)
            stats = rec.success_rate()
            console.print(
                Text(
                    f"  [{i}] {when}  ({stats})\n      {preview}",
                    style=MUTED,
                )
            )
        console.print()
        console.print(Text("Enter a number to resume, or press Enter to skip: ", style=TITLE), end="")
        try:
            choice = input().strip()
        except (EOFError, KeyboardInterrupt):
            console.print()
            return None

        if not choice:
            console.print(Text("Skipping resume.", style=MUTED))
            return None

        try:
            idx = int(choice) - 1
            if not (0 <= idx < len(sessions)):
                raise ValueError
        except ValueError:
            console.print(Text(f"Invalid choice '{choice}', skipping resume.", style=MUTED))
            return None

        ctx = SessionJournal.format_resume_context(sessions[idx])
        console.print()
        console.print(Rule("resume", style=BORDER))
        console.print(Text(ctx, style=MUTED))
        console.print(Rule(style=BORDER))
        console.print()
        return ctx

    # --- `clogem run <task>`: one full REPL turn then exit ---
    _single_run_mode = False
    _single_run_pending: Optional[str] = None
    _single_run_json_trace = False
    if getattr(_args, "subcommand", None) == "run":
        _run_task_text: Optional[str] = None
        if getattr(_args, "task_file", None):
            try:
                _run_task_text = Path(_args.task_file).read_text(encoding="utf-8").strip()
            except OSError as _e:
                print(f"[clogem run] Cannot read --task-file: {_e}", file=sys.stderr)
                raise SystemExit(1)
        elif getattr(_args, "task", None):
            _run_task_text = _args.task.strip()
        if not _run_task_text:
            print(
                "[clogem run] No task provided. Use positional argument or --task-file.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        session.run_auto_yes = bool(getattr(_args, "yes", False))
        _single_run_json_trace = bool(getattr(_args, "json_trace", False))
        if getattr(_args, "issue", None):
            session.linked_issue = int(_args.issue)
            from clogem.integrations.git_workflow import fetch_issue_context as _fetch_issue

            _ok_iss, _iss_body = await asyncio.to_thread(
                _fetch_issue, int(_args.issue)
            )
            if _ok_iss:
                _run_task_text = (
                    f"GitHub issue #{_args.issue} context:\n{_iss_body}\n\nTask:\n{_run_task_text}"
                )
            else:
                console.print(Text(_iss_body, style=LOG_WARN))
        _single_run_pending = _run_task_text
        _single_run_mode = True

    # --- `clogem resume`: show session picker before entering the REPL ---
    if getattr(_args, "subcommand", None) == "resume":
        _resume_context = _run_resume_picker(
            _journal,
            console=console,
            Text=Text,
            Rule=Rule,
            MUTED=MUTED,
            TITLE=TITLE,
            BORDER=BORDER,
        )

    first_turn = True
    _turn_started = False

    # Background vector index warmup (only for a real project root)
    if settings.vector_rag:
        try:
            from clogem.context.vector_index import warm_vector_index as _warm_vector_index
            from clogem.safety.workspace import is_plausible_project_root

            _warm_root = _repo_root()
            if not workspace_restricted and is_plausible_project_root(_warm_root):
                threading.Thread(
                    target=_warm_vector_index,
                    args=(_warm_root,),
                    kwargs={
                        "rebuild": settings.vector_rebuild,
                        "allow_download": settings.vector_allow_download,
                    },
                    daemon=True,
                ).start()
            else:
                logger.debug("Vector warm-up skipped: %s is not a project root", _warm_root)
        except Exception:
            logger.debug("Vector warm-up could not start", exc_info=True)

    while True:
        _turn_started = False
        try:
            memory = load_memory()
            mem_block = format_memory_for_prompt(memory)
            if _resume_context:
                mem_block = f"## Resume context\n{_resume_context}\n\n{mem_block}"

            if first_turn:
                console.print(Rule(style=BORDER))
                header = Text()
                header.append("clogem", style=TITLE)
                header.append("  ", style="")
                header.append("dual-agent loop", style=SUBTITLE)
                console.print(header)
                console.print(Rule(style=BORDER))
                console.print()
                console.print(
                    Text(
                        _llm_status_line(
                            "Codex LLM (draft + improve)",
                            "codex",
                            models.get("codex"),
                        ),
                        style=MUTED,
                    )
                )
                console.print(
                    Text(
                        _llm_status_line(
                            "Gemini LLM (review + summary)",
                            "gemini",
                            models.get("gemini"),
                        ),
                        style=MUTED,
                    )
                )
                console.print(
                    Text(
                        "Session: /build /plan /debug /agent /ask /research   "
                        "/codex/model <MODEL_ID|reset>   "
                        "/gemini/model <MODEL_ID|reset>   "
                        "/claude/model <MODEL_ID|reset>   "
                        "/grok/model <MODEL_ID|reset>   "
                        "/roles   /roles/<role>/<provider>   /config   "
                        "/repo/info /test /lint   "
                        "/run <cmd>   "
                        "/github/info <url|owner/repo>   "
                        "/github/clone <url|owner/repo> [dest]   "
                        "/mcp/plugins /mcp/tools <plugin> /mcp/call <plugin> <tool> [json]   "
                        "/rag/search <query>   "
                        "@path @folder   (Tab completes / and @)",
                        style=MUTED,
                    )
                )
                console.print()
                first_turn = False
            else:
                console.print()
                console.print(Rule(style=BORDER))
                console.print(Text("Next", style=TITLE))
                console.print(Rule(style=BORDER))
                console.print()

            # ---------- input (prompt_toolkit: / and @ dropdown when TTY) ----------

            if _single_run_mode and _single_run_pending is not None:
                task = _single_run_pending
                _single_run_pending = None
            else:
                task = await read_task_line()

            if not task:
                console.print(
                    Text(
                        "No input — type a task when you're ready.",
                        style=MUTED,
                    )
                )
                continue

            _begin_turn({"task_preview": task[:80]})
            _turn_started = True

            if workspace_restricted:
                _tl_parts = task.split(None, 1)
                _tok = _tl_parts[0].lower() if _tl_parts else ""
                _restricted_cmd = (
                    _tok
                    if _tok.startswith(("/build", "/plan", "/test", "/lint", "/run", "/rag/"))
                    else None
                )
                if _restricted_cmd:
                    console.print(
                        Text(
                            f"This folder is restricted ({workspace.reason}); {_restricted_cmd} "
                            "is unavailable. Start Clogem from a project folder or pass "
                            "--workspace PATH.",
                            style=LOG_WARN,
                        ),
                        soft_wrap=True,
                    )
                    if _single_run_mode:
                        break
                    continue

            # Build CommandContext once and reuse for both sync and async handlers
            _cmd_ctx = CommandContext(
                console=console,
                Text=Text,
                MUTED=MUTED,
                TITLE=TITLE,
                LOG_WARN=LOG_WARN,
                LOG_ERR=LOG_ERR,
                LOG_OK=LOG_OK,
                section_rule=section_rule,
                models=models,
                _codex_model=_codex_model,
                _gemini_model=_gemini_model,
                _claude_model=_claude_model,
                _grok_model=_grok_model,
                role_provider_map=role_provider_map,
                settings=settings,
                _repo_root=_repo_root,
                _select_test_cmd=_select_test_cmd,
                _select_lint_cmd=_select_lint_cmd,
                _run_local_command=_run_local_command,
                _parse_github_repo_ref=_parse_github_repo_ref,
                _github_repo_info=_github_repo_info,
                ensure_run_permissions=ensure_run_permissions,
                run_permissions=run_permissions,
                _run_with_ascii_progress=_run_with_ascii_progress,
                _run_proc=_run_proc,
                _shlex_split_cmd=_shlex_split_cmd,
                _mention_roots_list=_mention_roots_list,
                _resolve_mention_path=_resolve_mention_path,
                _path_allowed_for_mention=_path_allowed_for_mention,
                _read_file_for_mention=_read_file_for_mention,
                session=session,
                run_role=run_role,
                run_gemini=run_gemini,
                config_sources=config_sources,
                plan_ttl_hours=settings.plan_ttl_hours,
                memory_handler=_memory_handler,
                permissions_handler=_permissions_handler,
            )

            # Task pipeline registry (PDF, plan slash, CI-fix prep)
            _pdf_timeout = max(
                settings.pdf_timeout_sec,
                int(os.environ.get("CLOGEM_PDF_TIMEOUT_SEC", "180")),
            )

            async def _pdf_run_gemini(prompt: str, status_msg: str):
                return await run_gemini(prompt, status_msg, llm_timeout_sec=_pdf_timeout)

            async def _pdf_run_role(role: str, prompt: str, status_msg: str):
                return await run_role(role, prompt, status_msg, llm_timeout_sec=_pdf_timeout)

            async def _pdf_runner(t: str) -> bool:
                return await run_pdf_generation_pipeline(
                    t,
                    PdfPipelineDeps(
                        run_gemini=_pdf_run_gemini,
                        run_role=_pdf_run_role,
                        console=console,
                        Text=Text,
                        MUTED=MUTED,
                        TITLE=TITLE,
                        LOG_WARN=LOG_WARN,
                        LOG_ERR=LOG_ERR,
                        LOG_OK=LOG_OK,
                        section_rule=section_rule,
                        cwd=os.getcwd(),
                        timeout_sec=_pdf_timeout,
                        _shlex_split_cmd=_shlex_split_cmd,
                        _mention_roots_list=_mention_roots_list,
                        _resolve_mention_path=_resolve_mention_path,
                        _path_allowed_for_mention=_path_allowed_for_mention,
                        _read_file_for_mention=_read_file_for_mention,
                    ),
                )

            async def _plan_runner(t: str) -> bool:
                from clogem.services.plan_pipeline import run_plan_slash_command as _run_plan
                return await _run_plan(
                    t, _repo_root(),
                    console=console, Text=Text, MUTED=MUTED, LOG_OK=LOG_OK,
                    section_rule=section_rule, run_role=run_role,
                    ttl_hours=settings.plan_ttl_hours,
                )

            async def _ci_fix_prep(t: str):
                ok, logs = await asyncio.to_thread(_fetch_ci_logs, _repo_root())
                if ok and logs.strip():
                    return wrap_untrusted(
                        "CI logs", f"## CI logs\n\n{_scrub_context(logs, 'the CI logs')}"
                    )
                return None

            _pipeline_handled, _ci_ctx = await _run_task_pipelines(
                task,
                pdf_runner=_pdf_runner,
                plan_runner=_plan_runner,
                ci_fix_prep=_ci_fix_prep,
            )
            if _pipeline_handled:
                if _single_run_mode:
                    break
                continue

            # /resume — session picker
            if task.strip().lower() in ("/resume",):
                _resume_context = _run_resume_picker(
                    _journal,
                    console=console,
                    Text=Text,
                    Rule=Rule,
                    MUTED=MUTED,
                    TITLE=TITLE,
                    BORDER=BORDER,
                )
                continue

            # Sync slash commands (model, roles, config, repo/info, test, lint, run, etc.)
            handled, should_exit = await asyncio.to_thread(
                handle_pre_pipeline_command, task, _cmd_ctx
            )
            if should_exit:
                break
            if handled:
                if _single_run_mode:
                    break
                continue

            # Async slash commands (diff, branch, commit, pr, plan, rag/status)
            _async_handled, _async_exit = await _handle_async_commands(task, _cmd_ctx)
            if _async_exit:
                break
            if _async_handled:
                if _single_run_mode:
                    break
                continue

            task, session_directive = parse_session_directive(task)
            image_mentions = extract_image_mentions(task)
            task_clean, attach_block = expand_at_mentions(task)
            if attach_block:
                n_refs = attach_block.count("### ")
                console.print(
                    Text(
                        f"Loaded {n_refs} path(s) from @ mentions into build context.",
                        style=MUTED,
                    )
                )
                console.print()

            # Prepend CI logs context if available from pipeline registry
            if _ci_ctx:
                task_clean = _ci_ctx + (task_clean or "")

            session_tokens["codex"] = 0
            session_tokens["gemini"] = 0
            session_tokens["claude"] = 0
            session_tokens["grok"] = 0

            ensure_auto_permissions()

            mode_hint = CODEX_MODE_HINTS.get(session_directive or "", "")

            # ---------- Weather / news / live facts: Gemini + Google Search (skip Codex router) ----------
            _realtime_on = (
                os.environ.get("CLOGEM_GEMINI_REALTIME", "1").strip().lower()
                not in ("0", "false", "no", "off", "disabled")
            )
            if (
                _realtime_on
                and session_directive in (None, "ask")
                and not attach_block
                and needs_realtime_web_assist((task_clean or "").strip())
            ):
                trace_doing(
                    "This looks like a live weather/news question — using Gemini with "
                    "Google Search grounding (not the Codex router)."
                )
                local_block = local_datetime_context_block()
                rt_prompt = build_realtime_gemini_prompt(
                    local_block=local_block,
                    user_question=(task_clean or "").strip(),
                )
                backend_g = (
                    os.environ.get("CLOGEM_GEMINI_BACKEND", "auto").strip().lower()
                    or "auto"
                )
                if backend_g == "cli":
                    console.print(
                        Text(
                            "Tip: For live weather and news, use the Gemini SDK backend "
                            "(CLOGEM_GEMINI_BACKEND=auto or sdk). CLI mode cannot run Google Search grounding.",
                            style=MUTED,
                        )
                    )
                    console.print()
                rt_raw, rt_err, rt_rc = await run_gemini_grounded(
                    rt_prompt,
                    "Gemini: live web lookup...",
                )
                if rt_rc != 0:
                    trace_done(
                        "Gemini grounded lookup failed; retrying with non-grounded Gemini."
                    )
                    rt_raw, rt_err, rt_rc = await run_gemini(
                        rt_prompt,
                        "Gemini: live lookup fallback...",
                    )
                    if rt_rc != 0:
                        console.print()
                        _say(
                            f"[clogem] ERROR: Gemini live lookup exited with code {rt_rc}."
                        )
                        if (rt_err or "").strip():
                            console.print(
                                Text(redact_text((rt_err or "").strip())[:1200], style=LOG_ERR)
                            )
                        console.print()
                        _token_turn_footer()
                        continue
                chat_reply = (rt_raw or "").strip()
                chat_reply, auto_persists = extract_persist_directives(chat_reply)
                apply_persist_directives(memory, auto_persists)
                trace_done("Gemini live web reply ready.")
                live_reasoning_banner_chat(task or "(live web)")
                section_rule("Reply (Gemini + web)")
                console.print()
                console.print(chat_reply or "(empty reply)")
                console.print()
                _token_turn_footer()
                continue

            # ---------- /research: each model researches, then the orchestrator compiles ----------
            if session_directive == "research":
                research_task_body = (task_clean or "(no question)").strip()
                sources = (attach_block or "").strip()
                orch_provider = role_provider_map.get("orchestrator", "codex")
                panel = research_providers(orchestrator_provider=orch_provider)
                import sys as _sys

                _sys.stdout.write(f"{ACTIVITY_DIM}\n  Research{ACTIVITY_RESET}\n")
                _sys.stdout.flush()
                try:
                    research_raw, research_err, research_rc, reports_text, research_note = (
                        await conduct_multi_model_research(
                            question=research_task_body,
                            sources=sources,
                            providers=panel,
                            orchestrator_provider=orch_provider,
                            local_block=local_datetime_context_block(),
                            run_provider=run_provider,
                            run_gemini_grounded=run_gemini_grounded,
                        )
                    )
                except Exception:
                    logger.exception("/research failed")
                    console.print()
                    console.print(Text("  · Research  could not finish", style=MUTED))
                    console.print()
                    _token_turn_footer()
                    continue

                from clogem.ui import is_model_dump

                reply = (research_raw or "").strip()
                if research_rc != 0 or not reply or is_model_dump(reply):
                    console.print()
                    console.print(Text("  · Compiling  could not finish", style=MUTED))
                    console.print()
                    _token_turn_footer()
                    continue

                section_rule("Reply (/research)")
                console.print()
                console.print(reply)
                if (research_note or "").strip():
                    console.print(Text(research_note.strip(), style=MUTED))
                console.print()
                _token_turn_footer()
                continue

            if not (task or "").strip() and not attach_block:
                if session_directive == "build":
                    console.print(
                        Text(
                            "Add a description after /build, or use @path to point at files.",
                            style=MUTED,
                        )
                    )
                else:
                    console.print(
                        Text(
                            "No task text — describe what you want or use @file.",
                            style=MUTED,
                        )
                    )
                continue

            if session_directive != "build":
                mem_ctx = mem_block.strip() if mem_block.strip() else "(none yet)"
                ask_task_body = (attach_block or "") + (task_clean or "(no message)")
                mode_hint_block = CODEX_MODE_HINTS.get(session_directive or "", "")
                reply_label = f"/{session_directive}" if session_directive else "chat"
                ask_raw, ask_err, ask_rc = await run_role(
                    "orchestrator",
                    (mode_hint_block or "")
                    + ASK_MODE_PROMPT.replace("__MEMORY__", mem_ctx)
                    .replace(
                        "__CAPS__",
                        runtime_clogem_commands_capabilities_block(),
                    )
                    .replace("__TASK__", ask_task_body),
                    f"Orchestrator: {reply_label} reply...",
                )
                if ask_rc != 0:
                    console.print()
                    _say(
                        f"[clogem] ERROR: Codex exited with code {ask_rc} for {reply_label}."
                    )
                    if (ask_err or "").strip():
                        console.print(
                            Text(redact_text((ask_err or "").strip())[:800], style=LOG_ERR)
                        )
                    console.print()
                    _token_turn_footer()
                    continue
                chat_reply = ask_raw.strip()
                chat_reply, auto_persists = extract_persist_directives(chat_reply)
                apply_persist_directives(memory, auto_persists)
                trace_done(f"{reply_label} reply ready.")
                live_reasoning_banner_chat(task or reply_label)
                section_rule(f"Reply ({reply_label})")
                console.print()
                console.print(chat_reply or "(empty reply)")
                console.print()
                _token_turn_footer()
                continue

            mode = "workflow"
            trace_done(
                "Running /build; live narration starts below as each step runs."
            )
            live_reasoning_banner_build(task, mem_block)

            auto_context_block, symbol_dep_context_block = build_context_blocks(
                task=task,
                task_clean=task_clean,
                repo_root=_repo_root(),
                mention_pattern=_AT_MENTION,
                resolve_mention_path=_resolve_mention_path,
                mention_roots_list=_mention_roots_list,
                path_allowed_for_mention=_path_allowed_for_mention,
            )

            auto_context_block = _scrub_context(auto_context_block, "repository context")
            symbol_dep_context_block = _scrub_context(
                symbol_dep_context_block, "symbol context"
            )
            auto_context_block = wrap_untrusted("repository files", auto_context_block)
            symbol_dep_context_block = wrap_untrusted(
                "repository symbols", symbol_dep_context_block
            )

            frontend_ctx = frontend_context_for_task(task_clean, FRONTEND_RULES)
            frontend_rules = frontend_ctx.rules_block
            frontend_detected_for_turn = frontend_ctx.frontend_detected
            frontend_heavy_for_turn = frontend_ctx.frontend_heavy
            if frontend_heavy_for_turn:
                trace_done("Frontend-heavy task detected; applying the strict frontend rules.")

            if (
                session_directive == "build"
                and require_docker_for_validation
                and not _docker_available()
            ):
                print("Strict sandbox mode requires Docker, which is not available.")

            # ---------- generate ----------

            trace_doing(
                "I'm calling Codex with your task, CODEX.md rules, and any saved memory so I can get a first implementation pass."
            )
            visual_spec_block = ""
            if session_directive == "build" and image_mentions:
                trace_doing(
                    "Image @ mentions detected in /build; generating Gemini visual spec for Codex."
                )
                model_vs = (
                    os.environ.get("CLOGEM_IMAGE_SPEC_MODEL", "").strip()
                    or "gemini-2.5-flash"
                )
                # Keep vision spec generation on sync path for the same
                # google-genai async stability reason noted above.
                use_async_vs = False
                vs_parts: List[str] = []
                for img in image_mentions[:4]:
                    prompt_vs = (
                        "Describe this UI image in technical detail for implementation.\n"
                        "Focus on: layout structure, component hierarchy, spacing/grid, "
                        "visual styling (colors, typography, shadows, borders), interaction hints, "
                        "responsive behavior assumptions, and reusable component tokens.\n"
                        "Return markdown with sections: Layout, Components, Styling, Interactions, Responsiveness."
                    )
                    if use_async_vs:
                        vr = await gemini_generate_with_image_async(
                            prompt_vs,
                            model_vs,
                            img,
                            timeout_sec=_subprocess_timeout_sec() or 60,
                        )
                    else:
                        vr = gemini_generate_with_image(
                            prompt_vs,
                            model_vs,
                            img,
                            timeout_sec=_subprocess_timeout_sec() or 60,
                        )
                    if vr.returncode == 0 and (vr.text or "").strip():
                        try:
                            rel_img = os.path.relpath(img, _repo_root()).replace("\\", "/")
                        except ValueError:
                            rel_img = img
                        vs_parts.append(f"### {rel_img}\n{(vr.text or '').strip()}")
                if vs_parts:
                    visual_spec_block = (
                        "## Visual Spec (from @image mentions via Gemini Vision)\n\n"
                        + "\n\n".join(vs_parts)
                        + "\n\n"
                    )
                    trace_done(
                        "Visual Spec generated and prepended to Codex draft prompt."
                    )
                else:
                    trace_done(
                        "Could not generate Visual Spec from @image mentions; continuing without it."
                    )
            parallel_raw = ""
            architect_subtasks: List[SubTask] = []
            if mode == "workflow":
                try:
                    arch_prompt = ARCHITECT_SUBTASK_PROMPT.replace("__TASK__", task_clean or "")
                    arch_model = (
                        os.environ.get("CLOGEM_ARCHITECT_MODEL", "").strip()
                        or "gemini-2.5-pro"
                    )
                    had_prev_model = "gemini" in models
                    prev_model = models.get("gemini")
                    models["gemini"] = arch_model
                    try:
                        arch_out, _arch_err, arch_rc = await run_gemini(
                            arch_prompt, "Architect: planning parallel subtasks..."
                        )
                    finally:
                        if had_prev_model:
                            models["gemini"] = prev_model
                        else:
                            models.pop("gemini", None)
                    if arch_rc == 0:
                        architect_subtasks = _parse_subtasks_json(arch_out or "")
                except Exception:
                    logger.debug("Architect subtask generation failed", exc_info=True)
                    architect_subtasks = []

            if architect_subtasks:
                trace_done(
                    f"Architect pass created {len(architect_subtasks)} parallel team task(s)."
                )
                team_context = {
                    "mem_block": mem_block,
                    "mode_hint": mode_hint,
                    "frontend_rules": frontend_rules,
                }
                for st in architect_subtasks:
                    st.status = "queued"
                    _TEAM_STATUS[st.id] = "queued"
                _render_team_status_board()
                team_outputs = await asyncio.gather(
                    *[run_agent_team(st, team_context) for st in architect_subtasks]
                )
                for st in architect_subtasks:
                    _TEAM_STATUS[st.id] = st.status
                _render_team_status_board()
                joined = "\n\n".join(team_outputs).strip()
                integ_model = (
                    os.environ.get("CLOGEM_INTEGRATOR_MODEL", "").strip()
                    or "gemini-2.5-pro"
                )
                integ_prompt = INTEGRATION_REVIEW_PROMPT.replace("__OUTPUTS__", joined[:50000])
                had_prev_model = "gemini" in models
                prev_model = models.get("gemini")
                models["gemini"] = integ_model
                try:
                    integ_out, _integ_err, integ_rc = await run_gemini(
                        integ_prompt, "Integrator: merging team outputs..."
                    )
                finally:
                    if had_prev_model:
                        models["gemini"] = prev_model
                    else:
                        models.pop("gemini", None)
                if integ_rc == 0 and (integ_out or "").strip():
                    parallel_raw = (integ_out or "").strip()
                    trace_done("Integration review produced merged project edits.")
                else:
                    trace_done("Integration review unavailable; using concatenated team outputs.")
                    parallel_raw = joined
                _TEAM_STATUS.clear()
                _render_team_status_board()
            else:
                trace_done("Architect pass decided no parallel split; using sequential fallback.")
            tdd_extra_hint = ""
            if session_directive == "build":
                tdd_extra_hint = (
                    "\n\n## Automated validation loop (test-driven refinement)\n"
                    "Because the user asked for /build, you MUST write tests (create/update) when possible, "
                    "run them mentally (expect failures initially), and then implement fixes so that the repository's "
                    "detected test command passes.\n"
                    "For existing files, prefer unified diff blocks; for new files, use FILE: blocks.\n"
                )
            if parallel_raw:
                raw = parallel_raw
                draft_err = ""
                draft_rc = 0
            else:
                planner_block = ""
                plan_prompt = (
                    f"{mem_block}{attach_block}{auto_context_block}{symbol_dep_context_block}"
                    f"{frontend_rules}{mode_hint}\n\n"
                    "Create a concise implementation plan for this task. "
                    "Focus on major files to edit, tests to add/update, and likely edge cases.\n\n"
                    f"TASK:\n{task_clean}\n"
                )
                plan_raw, _plan_err, plan_rc = await run_role(
                    "planner",
                    plan_prompt,
                    "Planner: preparing implementation plan...",
                )
                if plan_rc == 0 and (plan_raw or "").strip():
                    planner_block = (
                        "\n\n## Planner guidance\n"
                        + (plan_raw or "").strip()[:4000]
                        + "\n"
                    )
                # Inject MCP context and fresh plan block into build prompt
                # Only references the user typed themselves: never ones that arrived via CI logs or @files.
                _mcp_ctx_block = _gather_mcp_context(task or "", settings)
                _plan_ctx_block = _read_plan_block(_repo_root(), settings.plan_ttl_hours)
                _used = []
                if attach_block:
                    _used.append(f"{attach_block.count('### ')} attached item(s)")
                if auto_context_block:
                    _used.append(f"repository context ({len(auto_context_block)} chars)")
                if symbol_dep_context_block:
                    _used.append("symbol context")
                if _plan_ctx_block:
                    _used.append("approved plan")
                if _mcp_ctx_block:
                    _used.append("MCP results")
                if _ci_ctx:
                    _used.append("CI logs")
                if mem_block.strip():
                    _used.append("saved memory")
                console.print(
                    Text("Context used: " + (", ".join(_used) if _used else "just your request"), style=MUTED),
                    soft_wrap=True,
                )
                with _stage("draft", provider=role_provider_map.get("coder", "codex")):
                    raw, draft_err, draft_rc = await run_role(
                        "coder",
                        f"{_mcp_ctx_block}{_plan_ctx_block}{visual_spec_block}{mem_block}{attach_block}{auto_context_block}{symbol_dep_context_block}{frontend_rules}{mode_hint}{planner_block}{CODEX_RULES}{CODEX_PATCH_RULES}"
                        f"{tdd_extra_hint}\n\nTASK:\n{task_clean}\n",
                        "Coder: drafting initial implementation...",
                        llm_timeout_sec=settings.build_timeout_sec,
                    )
                if draft_rc != 0:
                    trace_done(
                        "Codex draft failed; no diff/FILE output to continue with."
                    )
                    console.print()
                    _say(f"[clogem] ERROR: Codex draft exited with code {draft_rc}.")
                    if (draft_err or "").strip():
                        clip = redact_text((draft_err or "").strip())[:1200]
                        if len((draft_err or "").strip()) > 1200:
                            clip += "..."
                        console.print(Text(clip, style=LOG_ERR))
                    console.print(
                        Text(
                            "Set CLOGEM_CODEX_WORKDIR to your project folder if Codex should write elsewhere.",
                            style=MUTED,
                        )
                    )
                    console.print()
                    _token_turn_footer()
                    continue
                trace_done(
                    "Codex finished; I'm inspecting the response for unified diff patches and/or FILE blocks."
                )
            console.print()

            files = extract_files(raw)
            draft_diff = extract_unified_diff(raw)

            if files or draft_diff:
                trace_doing(
                    f"I'm applying Codex output (FILE blocks and/or unified diff patches), then I'll run preview/script hooks if relevant."
                )
                section_heading("PROJECT MODE")
                console.print()
                written_files = write_files(files, unified_diff_text=draft_diff)
                console.print()
                if written_files:
                    run_written_artifacts(written_files)
                else:
                    console.print(
                        Text(
                            "[clogem] No files written (all blocked, dry-run, or approval denied).",
                            style=LOG_WARN,
                        )
                    )
                console.print()

                # ---------- validation loop (close the loop) ----------
                if session_directive == "build":
                    max_attempts = 2
                    try:
                        max_attempts = max(
                            1, int(os.environ.get("CLOGEM_VALIDATION_MAX_ATTEMPTS", "2"))
                        )
                    except ValueError:
                        max_attempts = 2

                    validated = False
                    attempt = 1
                    while attempt <= max_attempts and not validated:
                        console.print(
                            Text(
                                f"[clogem] Validation attempt {attempt}/{max_attempts} (tests + lint + typecheck) ...",
                                style=MUTED,
                            )
                        )
                        ok, feedback = _run_validation_suite()
                        if ok:
                            validated = True
                            trace_done("Validation suite passed in sandbox.")
                            break

                        trace_done(
                            "Validation suite failed; feeding failure output to Codex for a second pass."
                        )
                        section_rule("Self-Correction feedback (validation failures)")
                        console.print(Text(feedback[:4000], style=LOG_WARN))
                        console.print()

                        if attempt >= max_attempts:
                            trace_done("Max validation attempts reached; proceeding to summary.")
                            break

                        # Ask Codex to fix the project so checks pass.
                        fix_prompt = f"""
{mem_block}{attach_block}{frontend_rules}{mode_hint}{CODEX_RULES}{CODEX_PATCH_RULES}

TASK:
{task_clean}

Self-Correction feedback (from automated validation run):
{feedback}

Fix the project so the test/lint/typecheck commands pass.
If tests still fail, iterate again (changes must make the validation commands pass).
Return project edits as:
- unified diff blocks for existing files
- FILE: blocks for new files
"""
                        improved_raw, imp_err, imp_rc = await run_role(
                            "coder", fix_prompt, "Coder: fixing via validation feedback..."
                        )
                        if imp_rc != 0:
                            console.print(
                                Text(
                                    f"[clogem] WARNING: Codex validation-fix exited with code {imp_rc}.",
                                    style=LOG_WARN,
                                )
                            )
                            break
                        improved_files = extract_files(improved_raw)
                        improved_diff = extract_unified_diff(improved_raw)
                        if not improved_files and not improved_diff:
                            console.print(
                                Text(
                                    "[clogem] WARNING: No FILE: blocks or diff patches returned from Codex fix pass.",
                                    style=LOG_WARN,
                                )
                            )
                            break

                        console.print()
                        trace_doing("Applying Codex validation-fix output (diff/FILE) ...")
                        written_fix_files = write_files(
                            improved_files, unified_diff_text=improved_diff
                        )
                        console.print()
                        if written_fix_files:
                            run_written_artifacts(written_fix_files)
                        else:
                            console.print(
                                Text(
                                    "[clogem] No files written from validation-fix pass.",
                                    style=LOG_WARN,
                                )
                            )
                        console.print()

                        attempt += 1

                trace_done(
                    "Files and any auto-runs are done; I'm asking Codex to fold this project into long-lived memory next."
                )

                run_visual = frontend_detected_for_turn or frontend_heavy_for_turn
                if run_visual:
                    trace_doing(
                        "Running visual UI validation (screenshot + Gemini vision review)."
                    )
                    visual_review = await run_visual_ui_review(task_clean)
                    if visual_review:
                        section_rule("Visual Review (Gemini Vision)")
                        console.print()
                        console.print(visual_review)
                        console.print()
                        trace_doing(
                            "Applying visual-review feedback with a final Codex fix pass."
                        )
                        visual_fix_prompt = f"""
{mem_block}{attach_block}{frontend_rules}{mode_hint}{CODEX_RULES}{CODEX_PATCH_RULES}

TASK:
{task_clean}

Visual Review Feedback:
{visual_review}

Fix the project to resolve visual/layout issues.
Return project edits as:
- unified diff blocks for existing files
- FILE: blocks for new files
"""
                        vraw, verr, vrc = await run_role(
                            "coder", visual_fix_prompt, "Coder: applying visual review fixes..."
                        )
                        if vrc == 0:
                            vfiles = extract_files(vraw)
                            vdiff = extract_unified_diff(vraw)
                            if vfiles or vdiff:
                                _ = write_files(vfiles, unified_diff_text=vdiff)
                                trace_done(
                                    "Visual review fixes applied from Codex diff/FILE output."
                                )
                            else:
                                trace_done(
                                    "Visual fix pass returned no FILE blocks or diff patches; skipped."
                                )
                        else:
                            if (verr or "").strip():
                                console.print(Text(redact_text((verr or "").strip())[:800], style=LOG_WARN))
                            trace_done("Visual fix pass failed; keeping prior project state.")

                await auto_memory_after_project_session(
                    memory, task, ", ".join(sorted(files.keys()))
                )
                _token_turn_footer()
                continue

            code = extract_code(raw)
            trace_done(
                "Single-artifact path: I'm keeping this code and moving to Gemini for a review pass that doesn't see Codex's earlier chat."
            )
            console.print()

            trace_doing(
                "I'm printing Codex's first draft, then I'll call Gemini with only the code + GEMINI.md rules."
            )
            section_rule("Initial output (Codex)")
            console.print()
            console.print(code)
            console.print()

            # ---------- review ----------

            trace_doing(
                "I'm calling Gemini now to critique the draft (risks, style, missing pieces)—independent of Codex's voice."
            )
            git_ctx_block = ""
            try:
                if os.environ.get("CLOGEM_GIT_CONTEXT", "1").strip().lower() not in (
                    "0",
                    "false",
                    "no",
                    "off",
                    "disabled",
                ):
                    from clogem.context.git_context import build_recent_git_log_context

                    abs_files: List[str] = []
                    for m in _AT_MENTION.finditer(task or ""):
                        p = m.group(1) or m.group(2) or m.group(3)
                        if not p:
                            continue
                        abs_p = _resolve_mention_path(p.strip())
                        if not abs_p:
                            continue
                        roots = _mention_roots_list()
                        if not _path_allowed_for_mention(abs_p, roots):
                            continue
                        if os.path.isfile(abs_p):
                            abs_files.append(os.path.realpath(abs_p))
                    git_ctx_block = build_recent_git_log_context(
                        _repo_root(),
                        abs_files,
                        max_entries_per_file=3,
                        max_total_chars=6000,
                    )
            except Exception:
                logger.debug("Git context block generation failed", exc_info=True)
                git_ctx_block = ""
            git_ctx_block = wrap_untrusted(
                "recent git history", _scrub_context(git_ctx_block, "recent git history")
            )
            review_context = (
                f"{mem_block}{attach_block}{frontend_rules}{mode_hint}{GEMINI_RULES}"
                f"{git_ctx_block}"
            )
            review, gem_rev_err, gem_rev_rc = await run_role(
                "reviewer",
                build_gemini_review_prompt(review_context, code),
                "Reviewer: writing structured review...",
            )
            if gem_rev_rc != 0:
                trace_done("Gemini review failed; stopping this build turn.")
                console.print()
                _say(f"[clogem] ERROR: Gemini exited with code {gem_rev_rc}.")
                if (gem_rev_err or "").strip():
                    clip = redact_text((gem_rev_err or "").strip())[:1200]
                    if len((gem_rev_err or "").strip()) > 1200:
                        clip += "..."
                    console.print(Text(clip, style=LOG_ERR))
                console.print(
                    Text(
                        "Free-tier quotas or network issues can cause long waits or failures. "
                        "Try again or set CLOGEM_SUBPROCESS_TIMEOUT_SEC.",
                        style=MUTED,
                    )
                )
                console.print()
                _token_turn_footer()
                continue
            trace_done(
                "Review is back; I'm going to feed Gemini's text to Codex as the sole improvement signal."
            )
            console.print()

            section_rule("Review (Gemini)")
            console.print()
            console.print(review)
            console.print()

            # ---------- improve ----------

            trace_doing(
                "I'm calling Codex again with the original code, Gemini's review, and the same generation rules so it can revise in place."
            )
            codex_improve_prompt = f"""
{mem_block}{attach_block}{frontend_rules}{mode_hint}{CODEX_RULES}{CODEX_PATCH_RULES}

You wrote:

{code}

Feedback:

{review}

Improve the code.
Return ONLY code.
"""
            improved_raw = ""
            imp_err = ""
            imp_rc = 1
            stream_diffs = (
                role_provider_map.get("coder", "codex") == "codex"
                and os.environ.get("CLOGEM_STREAM_DIFFS", "0").strip().lower()
                not in ("0", "false", "no", "off", "disabled")
                and sys.stdout.isatty()
            )

            if stream_diffs:
                try:
                    import threading
                    import time
                    import subprocess
                    from rich.live import Live

                    diff_text = Text("[clogem] Streaming diff (v1 vs v2) ...", style=LOG_TRACE)

                    args, _stdin_text = _codex_argv(codex_improve_prompt)
                    proc = subprocess.Popen(
                        args,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        bufsize=1,
                        env=provider_env("codex"),
                    )
                    try:
                        if proc.stdin is not None:
                            proc.stdin.write(_stdin_text)
                            proc.stdin.close()
                    except OSError:
                        logger.debug("Could not write the prompt to codex stdin", exc_info=True)
                    stdout_buf: List[str] = []
                    stderr_buf: List[str] = []

                    def _drain(stream, sink: List[str]) -> None:
                        try:
                            for chunk in iter(lambda: stream.readline(), ""):
                                if not chunk:
                                    break
                                sink.append(chunk)
                        except Exception:
                            logger.debug("Streaming codex stderr drain failed", exc_info=True)
                            return

                    t_err = threading.Thread(
                        target=_drain, args=(proc.stderr, stderr_buf), daemon=True
                    )
                    t_err.start()

                    def _try_extract_fenced_code(s: str) -> Optional[str]:
                        m = re.search(r"```(?:\\w+)?\\n([\\s\\S]*?)```", s)
                        if not m:
                            return None
                        return (m.group(1) or "").strip() or None

                    last_code = None
                    last_render = 0.0

                    with Live(diff_text, console=console, refresh_per_second=4) as live:
                        while True:
                            line = ""
                            if proc.stdout is not None:
                                line = proc.stdout.readline() or ""
                            if line:
                                stdout_buf.append(line)
                                now = time.monotonic()
                                if now - last_render >= 1.0:
                                    raw_now = "".join(stdout_buf)
                                    cand_code = _try_extract_fenced_code(raw_now)
                                    if cand_code and cand_code != last_code:
                                        last_code = cand_code
                                        diff_output = get_diff(code, cand_code)
                                        diff_output = diff_output[:4000]
                                        live.update(Text(diff_output or "", style=LOG_TRACE))
                                        last_render = now

                            rc = proc.poll()
                            if rc is not None and not line:
                                break
                            if rc is not None and proc.stdout is not None:
                                # Drain any remaining stdout.
                                rest = proc.stdout.read() or ""
                                if rest:
                                    stdout_buf.append(rest)
                                break

                    proc.wait(timeout=_subprocess_timeout_sec() or None)
                    if t_err.is_alive():
                        t_err.join(timeout=1.0)

                    improved_raw = "".join(stdout_buf)
                    imp_err = "".join(stderr_buf)
                    imp_rc = proc.returncode or 1
                    combined = (improved_raw or "") + "\n" + (imp_err or "")
                    _record_tokens("codex", combined)
                except Exception:
                    logger.debug("Streaming diff mode failed; falling back", exc_info=True)
                    # If streaming fails, fall back to the normal non-streaming path.
                    improved_raw, imp_err, imp_rc = await run_role(
                        "coder",
                        codex_improve_prompt,
                        "Coder: applying reviewer feedback...",
                    )
            else:
                improved_raw, imp_err, imp_rc = await run_role(
                    "coder",
                    codex_improve_prompt,
                    "Coder: applying reviewer feedback...",
                )
            if imp_rc != 0:
                console.print(
                    Text(
                        f"[clogem] WARNING: Codex revision exited with code {imp_rc}; "
                        "using the first draft for diff/summary.",
                        style=LOG_WARN,
                    )
                )
                if (imp_err or "").strip():
                    clip = redact_text((imp_err or "").strip())[:800]
                    if len((imp_err or "").strip()) > 800:
                        clip += "..."
                    console.print(Text(clip, style=LOG_WARN))
                improved_raw = raw
            improved = extract_code(improved_raw)
            trace_done(
                "Revision is in; I'm computing a unified diff between the first and second Codex outputs next."
            )
            console.print()

            section_rule("Revised output (Codex)")
            console.print()
            console.print(improved)
            console.print()

            # ---------- diff ----------

            trace_doing(
                "I'm running a local unified diff (v1 vs v2) so you can see exactly what changed line by line."
            )
            diff_output = get_diff(code, improved)
            trace_done("Diff is computed; I'm moving on to a plain-language summary of the improvements.")
            console.print()

            section_rule("Diff (system)")
            console.print()
            console.print(diff_output)
            console.print()

            # ---------- summary ----------

            trace_doing(
                "I'm sending both versions to Gemini and asking for a short recap of what got better—not another code edit."
            )
            summary, gem_sum_err, gem_sum_rc = await run_role(
                "summariser",
                f"""
{mem_block}{attach_block}{frontend_rules}{mode_hint}{GEMINI_RULES}

Compare and summarize improvements.

OLD:
{code}

NEW:
{improved}
""",
                "Summariser: summarizing improvements...",
            )
            if gem_sum_rc != 0:
                summary = (
                    f"(Gemini summary unavailable: CLI exited with code {gem_sum_rc}.)"
                )
                if (gem_sum_err or "").strip():
                    summary += "\n" + (gem_sum_err or "").strip()[:600]
                console.print(
                    Text(
                        "[clogem] WARNING: Gemini summary step failed; see placeholder text in Summary section.",
                        style=LOG_WARN,
                    )
                )
            _say(
                "[clogem] Gemini summary step finished; printing the summary text below."
            )
            trace_done(
                "Summary text received; next I persist session memory (another Codex call), then this turn ends."
            )
            console.print()

            section_rule("Summary (Gemini)")
            console.print()
            console.print(summary)
            console.print()

            await auto_memory_after_code_session(memory, task, summary)
            _token_turn_footer()
        except KeyboardInterrupt:
            console.print()
            console.print(
                Text(
                    "Press Ctrl+C again to exit clogem.",
                    style=MUTED,
                )
            )
            try:
                while True:
                    time.sleep(0.3)
            except KeyboardInterrupt:
                console.print()
                console.print(Text("Goodbye.", style=TITLE))
                raise SystemExit(0) from None
        finally:
            if _turn_started:
                _tr = _end_turn()
                _trace_path = _write_last_turn(
                    _tr,
                    os.path.join(str(_state), "logs") if workspace_restricted else settings.log_dir,
                )
                _turn_started = False
                # Record this turn in the session journal for /resume
                if task:
                    _journal.record_turn(
                        task,
                        files_written=list(session.written_files),
                        success=(_tr is None or _tr.success),
                    )
                if _single_run_mode:
                    if _single_run_json_trace and _trace_path:
                        console.print(Text(f"[clogem] trace: {_trace_path}", style=MUTED))
                    _journal.close(memory_notes=format_memory_for_prompt(load_memory()))
                    raise SystemExit(0 if (_tr and _tr.success) else 1)

    # Flush the journal when the REPL loop exits normally
    try:
        _journal.close(memory_notes=format_memory_for_prompt(load_memory()))
    except Exception:
        pass


def codex_permission_args(granted: object) -> list[str]:
    """Codex flags for unattended workspace writes.

    Codex 0.147 removed ``--full-auto``. ``--approve-for-me`` is the
    replacement: automatic review inside the workspace-write sandbox.
    """
    if not granted:
        return []
    return ["--sandbox", "workspace-write", "--approve-for-me"]


def turn_timeout(status_msg: str, base: int, *, floor: int = 0) -> int:
    """Research is allowed to take several minutes. Other turns keep ``base``."""
    if "research" in (status_msg or "").lower():
        floor = max(floor, 300)
    return max(int(base), floor, 1)


def main() -> None:
    import asyncio
    import sys

    from clogem.services.setup_wizard import apply_saved_env

    loaded = apply_saved_env()
    for warning in loaded.warnings:
        sys.stderr.write(f"clogem: {warning}\n")
    asyncio.run(async_main())


def god_mode_main() -> None:
    """Entry point for `clogem-god-mode`: launches clogem with all permissions pre-granted."""
    import os

    os.environ["CLOGEM_GOD_MODE"] = "1"
    main()


if __name__ == "__main__":
    main()
