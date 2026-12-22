"""``clogem doctor``: one report that says what works, what does not and the exact fix.

Everything that touches the machine (finding programs, running them, calling a key check
endpoint) goes through ``DoctorContext`` so each state can be tested with a scripted fake.
Setup and the boot screen reuse ``check_provider`` for their per-provider messages.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from clogem.core import keystore
from clogem.core.redact import mask_secret, redact_text


@dataclass
class RunResult:
    code: int
    stdout: str = ""
    stderr: str = ""


Which = Callable[[str], Optional[str]]
Run = Callable[..., RunResult]
HttpGet = Callable[..., Tuple[int, str]]


def _default_run(argv: Sequence[str], timeout: float = 10.0) -> RunResult:
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout)
        return RunResult(p.returncode, p.stdout or "", p.stderr or "")
    except subprocess.TimeoutExpired:
        return RunResult(124, "", "timed out")
    except OSError as e:
        return RunResult(127, "", str(e))


def _default_http_get(url: str, headers: Mapping[str, str], timeout: float = 6.0) -> Tuple[int, str]:
    req = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


@dataclass
class DoctorContext:
    environ: Dict[str, str]
    which: Which
    run: Run = _default_run
    http_get: HttpGet = _default_http_get
    home: Path = field(default_factory=Path.home)
    offline: bool = False
    repo_root: str = field(default_factory=os.getcwd)
    key_file: Optional[Path] = None
    required: Optional[Set[str]] = None
    role_map: Optional[Dict[str, str]] = None
    fix: bool = False


@dataclass
class ProviderStatus:
    name: str
    state: str  # ready | unverified | missing | not-signed-in | bad-key | too-old
    detail: str = ""
    fix: str = ""
    cli_path: Optional[str] = None
    cli_version: Optional[str] = None
    has_key: bool = False
    backend: str = ""
    model: str = ""

    @property
    def usable(self) -> bool:
        return self.state in ("ready", "unverified")


@dataclass
class Check:
    section: str
    label: str
    status: str  # ok | warn | fail | info
    detail: str = ""
    fix: str = ""


@dataclass
class Report:
    checks: List[Check] = field(default_factory=list)
    providers: Dict[str, ProviderStatus] = field(default_factory=dict)
    fixes_applied: List[str] = field(default_factory=list)


_SPECS: Dict[str, Dict[str, Any]] = {
    "codex": {
        "label": "Codex", "cmd_env": "CLOGEM_CODEX_CMD", "cmd": "codex", "keys": ("OPENAI_API_KEY",),
        "key_cmd": "openai", "pkg": "@openai/codex", "help": ("exec", "--help"),
        "flags": ("--sandbox", "--approve-for-me", "--skip-git-repo-check"), "login": ("login", "status"),
        "login_fix": "codex login", "backend_env": "CLOGEM_CODEX_BACKEND", "model_env": "CLOGEM_CODEX_MODEL",
        "url": "https://api.openai.com/v1/models",
    },
    "gemini": {
        "label": "Gemini", "cmd_env": "CLOGEM_GEMINI_CMD", "cmd": "gemini",
        "keys": ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "key_cmd": "gemini", "pkg": "@google/gemini-cli",
        "help": ("--help",), "flags": ("--skip-trust", "--yolo"), "login": None,
        "login_fix": "run gemini once and sign in", "backend_env": "CLOGEM_GEMINI_BACKEND",
        "model_env": "CLOGEM_GEMINI_MODEL", "url": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
    },
    "claude": {
        "label": "Claude", "cmd_env": None, "cmd": None, "keys": ("ANTHROPIC_API_KEY",), "key_cmd": "claude",
        "pkg": None, "help": None, "flags": (), "login": None, "login_fix": "", "backend_env": "CLOGEM_CLAUDE_BACKEND",
        "model_env": "CLOGEM_CLAUDE_MODEL", "url": "https://api.anthropic.com/v1/models",
    },
    "grok": {
        "label": "Grok", "cmd_env": "CLOGEM_GROK_CMD", "cmd": "grok", "keys": ("XAI_API_KEY",), "key_cmd": "grok",
        "pkg": None, "help": None, "flags": (), "login": None, "login_fix": "run grok once and finish the browser sign-in",
        "backend_env": "CLOGEM_GROK_BACKEND", "model_env": "CLOGEM_GROK_MODEL", "url": "https://api.x.ai/v1/models",
    },
}
PROVIDER_ORDER = ("codex", "gemini", "claude", "grok")
DEFAULT_REQUIRED = {"codex", "gemini"}


def _install_hint(name: str) -> str:
    spec = _SPECS[name]
    parts = ["clogem setup"]
    if spec["pkg"]:
        parts.append(f"npm install -g {spec['pkg']}")
    elif name == "grok":
        parts.append("curl -fsSL https://x.ai/cli/install.sh | bash")
    return " (or: ".join([parts[0], ", ".join(parts[1:]) + ")"]) if len(parts) > 1 else parts[0]


def _headers(name: str, key: str) -> Dict[str, str]:
    if name == "gemini":
        return {"x-goog-api-key": key}
    if name == "claude":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"}


def _version_of(text: str) -> Optional[str]:
    m = re.search(r"\d+\.\d+(?:\.\d+)?", text or "")
    return m.group(0) if m else None


def _proxy_note(environ: Mapping[str, str]) -> str:
    proxies = [k for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy") if environ.get(k)]
    if proxies:
        return f" A proxy is set ({proxies[0]}); check that it allows this host."
    return " If you are behind a proxy, set HTTPS_PROXY."


def check_provider(name: str, ctx: DoctorContext) -> ProviderStatus:
    spec = _SPECS[name]
    env = ctx.environ
    st = ProviderStatus(
        name=name, state="missing",
        backend=(env.get(spec["backend_env"]) or "auto"),
        model=(env.get(spec["model_env"]) or "default"),
    )
    key_name = next((k for k in spec["keys"] if str(env.get(k, "")).strip()), None)
    key = str(env.get(key_name, "")).strip() if key_name else ""
    st.has_key = bool(key)

    # --- the command-line tool ---
    cli_ok = False
    cli_problem: Optional[Tuple[str, str, str]] = None  # state, detail, fix
    if spec["cmd"]:
        raw = (env.get(spec["cmd_env"]) or "").strip() or spec["cmd"]
        try:
            parts = shlex.split(raw)
        except ValueError:
            parts = raw.split()
        exe = parts[0] if parts else spec["cmd"]
        path = ctx.which(exe) or (exe if os.path.isfile(exe) else None)
        if path:
            st.cli_path = path
            st.cli_version = _version_of(ctx.run([*parts, "--version"]).stdout)
            if spec["help"]:
                helped = ctx.run([*parts, *spec["help"]])
                text = helped.stdout + helped.stderr
                absent = [f for f in spec["flags"] if f not in text]
                if helped.code == 0 and absent:
                    cli_problem = (
                        "too-old",
                        f"{spec['label']} CLI is too old: it lacks {', '.join(absent)}.",
                        f"npm install -g {spec['pkg']}@latest" if spec["pkg"] else "update the CLI",
                    )
            if cli_problem is None and spec["login"]:
                if ctx.run([*parts, *spec["login"]]).code != 0:
                    cli_problem = (
                        "not-signed-in", f"{spec['label']} CLI is installed but not signed in.", spec["login_fix"]
                    )
            if cli_problem is None:
                cli_ok = True

    # --- the API key ---
    key_state: Optional[str] = None
    key_note = ""
    if key:
        if ctx.offline:
            key_state, key_note = "unverified", "offline check: key present, not verified"
        else:
            try:
                code, _body = ctx.http_get(spec["url"], _headers(name, key))
            except (OSError, ValueError) as e:
                key_state = "unverified"
                key_note = f"could not reach {spec['label']} to verify the key ({type(e).__name__})." + _proxy_note(env)
            else:
                if code in (401, 403):
                    key_state, key_note = "bad", f"{key_name} was rejected (HTTP {code})"
                elif 200 <= code < 300:
                    key_state, key_note = "valid", f"{key_name} works ({mask_secret(key)})"
                else:
                    key_state, key_note = "unverified", f"key check answered HTTP {code}; not verified"

    if cli_ok:
        st.state = "ready"
        st.detail = f"CLI {st.cli_path}" + (f" {st.cli_version}" if st.cli_version else "")
        if spec["login"]:
            st.detail += ", signed in"
        if key_state == "bad":
            st.detail += f"; the saved key was rejected: run clogem key {spec['key_cmd']}"
    elif key_state == "valid":
        st.state = "ready"
        st.detail = f"API key: {key_note}"
        if cli_problem:
            st.detail += f" (CLI not used: {cli_problem[1]})"
    elif key_state == "unverified":
        st.state = "unverified"
        st.detail = f"API key present; {key_note}"
    elif key_state == "bad":
        st.state = "bad-key"
        st.detail = key_note
        st.fix = f"clogem key {spec['key_cmd']}"
    elif cli_problem:
        st.state, st.detail, st.fix = cli_problem
        if spec["key_cmd"]:
            st.fix += f"  (or save a key: clogem key {spec['key_cmd']})"
    else:
        st.state = "missing"
        st.detail = f"{spec['label']} is not set up."
        st.fix = _install_hint(name) if spec["cmd"] else f"clogem key {spec['key_cmd']}"
        if spec["cmd"]:
            st.fix += f"  (or save a key: clogem key {spec['key_cmd']})"
    return st


# ---------------------------------------------------------------- the whole report
def _row(rep: Report, section: str, label: str, status: str, detail: str = "", fix: str = "") -> None:
    rep.checks.append(Check(section, label, status, redact_text(detail), redact_text(fix)))


def _node_major(text: str) -> Optional[int]:
    m = re.search(r"v?(\d+)\.", text or "")
    return int(m.group(1)) if m else None


def run_doctor(ctx: DoctorContext) -> Report:
    from clogem.core.config_loader import config_file_paths
    from clogem.core.paths import data_root, state_dir
    from clogem.providers.role_mapping import DEFAULT_ROLE_PROVIDER_MAP

    rep = Report()
    env = ctx.environ
    roles = dict(DEFAULT_ROLE_PROVIDER_MAP)
    roles.update(ctx.role_map or {})
    if ctx.required is not None:
        required = set(ctx.required)
    else:
        # Grok is the default planner but Clogem falls back to Codex when it is missing, so it is
        # only required when the user assigned a role to it explicitly.
        explicit = ctx.role_map or {}
        required = {p for r, p in roles.items() if not (p == "grok" and r not in explicit)}

    # --- environment ---
    try:
        from importlib.metadata import version as _v

        clogem_version = _v("clogem")
    except Exception:  # noqa: BLE001
        clogem_version = "unknown"
    _row(rep, "System", "Clogem version", "info", clogem_version)
    py_ok = sys.version_info >= (3, 10)
    _row(rep, "System", "Python", "ok" if py_ok else "fail", sys.version.split()[0], "" if py_ok else "install Python 3.10 or newer")
    node = ctx.run(["node", "--version"]) if ctx.which("node") else RunResult(127)
    major = _node_major(node.stdout)
    if node.code != 0 or major is None:
        _row(rep, "System", "Node.js", "warn", "not found", "install Node.js 20 or newer (needed to install Codex and Gemini)")
    elif major < 20:
        _row(rep, "System", "Node.js", "warn", node.stdout.strip(), "upgrade to Node.js 20 or newer (nvm install 20)")
    else:
        _row(rep, "System", "Node.js", "ok", node.stdout.strip())
    _row(rep, "System", "Install folder", "info", str(Path(__file__).resolve().parents[1]))
    _row(rep, "System", "Data folder", "info", str(data_root(ctx.home, env)))
    _row(rep, "System", "State folder", "info", str(state_dir(ctx.home, env)))
    cfgs = [f"{label}: {p}" for label, p in config_file_paths(ctx.repo_root)]
    _row(rep, "System", "Config files in effect", "info", "; ".join(cfgs) if cfgs else "none (defaults and environment only)")

    # --- key file ---
    kf = ctx.key_file or keystore.key_file_path(env, ctx.home)
    if not kf.exists():
        _row(rep, "Keys", "Key file", "info", f"{kf} (none yet; clogem key <provider> creates it)")
    else:
        problems = keystore.permission_problems(kf)
        names = ", ".join(f"{n} {mask_secret(v)}" for n, v in keystore.read_values(kf).items()) or "no keys"
        if problems and ctx.fix and keystore.repair_permissions(kf):
            rep.fixes_applied.append(f"Tightened permissions on {kf} to owner-only (0600/0700).")
            problems = keystore.permission_problems(kf)
        if problems:
            _row(rep, "Keys", "Key file permissions", "warn", "; ".join(problems), f"chmod 600 {kf}  (or: clogem doctor --fix)")
        _row(rep, "Keys", "Key file", "ok" if not problems else "warn", f"{kf}: {names}")
    try:
        from clogem.services.legacy_env import legacy_blocks

        old = legacy_blocks(ctx.home)
    except Exception:  # noqa: BLE001
        old = {}
    if old:
        _row(rep, "Keys", "Keys in shell startup files", "warn",
             "an older setup stored keys in " + ", ".join(str(p) for p in old), "clogem setup  (moves them into the key file)")

    for path, values in old.items():
        if "CLOGEM_AUTO_PERMISSIONS" in values:
            _row(rep, "Keys", "Permission default from an older setup", "warn",
                 f"{path} sets CLOGEM_AUTO_PERMISSIONS={values['CLOGEM_AUTO_PERMISSIONS']}, which overrides the "
                 "question Clogem asks on the first /build",
                 "clogem setup  (removes the old block), or delete that line yourself")

    # --- providers ---
    for name in PROVIDER_ORDER:
        st = check_provider(name, ctx)
        rep.providers[name] = st
        is_required = name in required
        if st.usable:
            status = "ok" if st.state == "ready" else "warn"
        else:
            status = "fail" if is_required else "info"
        optional_note = " (optional; the planner falls back to Codex)" if name == "grok" else " (optional)"
        label = f"{_SPECS[name]['label']}" + (" (needed for your roles)" if is_required else optional_note)
        _row(rep, "Providers", label, status,
             f"{st.detail.rstrip('.')}. Backend: {st.backend}. Model: {st.model}.", st.fix)

    # --- features ---
    for mod, label, how in (
        ("lancedb", "Vector search (RAG)", "clogem install vector   (about 1 GB; removable with --remove)"),
        ("playwright", "Visual review", "clogem install visual   (about 300 MB; removable with --remove)"),
    ):
        on = importlib.util.find_spec(mod) is not None
        _row(rep, "Features", label, "ok" if on else "info", "enabled" if on else "not installed", "" if on else how)
    try:
        from clogem.services.features import missing_after_update

        for name in missing_after_update(state_dir(ctx.home, env)):
            _row(rep, "Features", f"{name} was installed for an earlier version", "warn",
                 "an update builds a fresh environment, so it is not in this one", f"clogem install {name}")
    except Exception:  # noqa: BLE001 - never let a feature note break the report
        pass
    ctags = ctx.which("ctags")
    uni = bool(ctags) and "Universal Ctags" in ctx.run([ctags, "--version"]).stdout
    _row(rep, "Features", "universal-ctags (symbol lookup for @Name)", "ok" if uni else "info",
         "found" if uni else "not found or not Universal Ctags",
         "" if uni else "sudo apt-get install universal-ctags  (macOS: brew install universal-ctags)")

    # --- safety and data ---
    docker = bool(ctx.which("docker")) and ctx.run(["docker", "version"]).code == 0
    _row(rep, "Safety", "Validation sandbox isolation", "ok" if docker else "warn",
         "docker available: --validation-docker runs with no network, read-only, as your user"
         if docker else "local only: commands run on your machine without container isolation",
         "" if docker else "install Docker and use --validation-docker for isolated runs")
    from clogem.state.trust import TrustStore

    trust = TrustStore(os.path.join(str(state_dir(ctx.home, env)), "trust.json"))
    ws = trust.workspaces()
    _row(rep, "Safety", "Trusted folders", "info", f"{len(ws)}" + (": " + ", ".join(ws[:5]) if ws else " (none yet)"))
    _row(rep, "Safety", "Trusted MCP plugins", "info", ", ".join(trust.mcp_names()) or "none")
    perms = (env.get("CLOGEM_AUTO_PERMISSIONS") or "").strip() or _saved_setting("auto_permissions", ctx)
    _row(rep, "Safety", "Codex/Gemini permissions", "info",
         perms if perms else "not answered yet (asked on the first /build)")
    sent: Dict[str, List[str]] = {}
    for role, provider in sorted(roles.items()):
        sent.setdefault(provider, []).append(role)
    for provider, rs in sorted(sent.items()):
        _row(rep, "Data", f"Sent to {provider}", "info",
             f"roles {', '.join(rs)}: your prompt, @files, repo context, git history, CI logs, trusted MCP results, plan and memory (secrets redacted)")
    try:
        from clogem.state.cache_admin import cache_status, format_size

        infos = cache_status(ctx.repo_root)
        total = sum(i.size_bytes for i in infos)
        _row(rep, "Data", "Caches and history", "info",
             f"{format_size(total)} in {sum(1 for i in infos if i.exists)} store(s); see: clogem cache status")
    except Exception:  # noqa: BLE001
        _row(rep, "Data", "Caches and history", "info", "unavailable")
    return rep


def _saved_setting(key: str, ctx: DoctorContext) -> str:
    try:
        from clogem.core.config_loader import _read_toml
        from clogem.core.paths import config_dir

        data, _problem = _read_toml(config_dir(ctx.home, ctx.environ) / "config.toml")
        return str(data.get(key, "") or "")
    except Exception:  # noqa: BLE001
        return ""


def doctor_exit_code(rep: Report) -> int:
    return 1 if any(c.status == "fail" for c in rep.checks) else 0


_ICON = {"ok": "ok  ", "warn": "warn", "fail": "FAIL", "info": "    "}
_COLOR = {"ok": "\033[32m", "warn": "\033[33m", "fail": "\033[31m", "info": "\033[2m"}


def render_report(rep: Report, *, color: bool = False) -> List[str]:
    lines: List[str] = []
    section = ""
    for c in rep.checks:
        if c.section != section:
            section = c.section
            lines.append("")
            lines.append(f"\033[1m{section}\033[0m" if color else section)
        tag = _ICON[c.status]
        if color:
            tag = f"{_COLOR[c.status]}{tag}\033[0m"
        lines.append(f"  [{tag}] {c.label}: {c.detail}".rstrip())
        if c.fix:
            lines.append(f"         fix: {c.fix}")
    for note in rep.fixes_applied:
        lines.append(f"  fixed: {note}")
    lines.append("")
    bad = sum(1 for c in rep.checks if c.status == "fail")
    lines.append("Everything needed is working." if not bad else f"{bad} problem(s) need attention; see the fix lines above.")
    return [redact_text(x) for x in lines]


def report_to_json(rep: Report) -> Dict[str, Any]:
    return {
        "ok": doctor_exit_code(rep) == 0,
        "checks": [c.__dict__ for c in rep.checks],
        "providers": {n: {k: v for k, v in p.__dict__.items()} for n, p in rep.providers.items()},
        "fixes_applied": list(rep.fixes_applied),
    }


def run_doctor_command(*, as_json: bool, fix: bool, offline: bool, role_cli: Sequence[str] = ()) -> int:
    """Entry point for ``clogem doctor``. Returns the process exit code."""
    import json
    import shutil

    from clogem.providers.role_mapping import parse_role_provider_map_env, parse_role_provider_pairs

    env = dict(os.environ)
    explicit: Dict[str, str] = {}
    try:
        explicit.update(parse_role_provider_map_env(env.get("CLOGEM_ROLE_PROVIDER_MAP", "")))
        explicit.update(parse_role_provider_pairs(list(role_cli)))
    except ValueError:
        pass
    ctx = DoctorContext(
        environ=env,
        which=shutil.which,
        offline=offline or env.get("CLOGEM_DOCTOR_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on"),
        role_map=explicit or None,
        fix=fix,
    )
    rep = run_doctor(ctx)
    if as_json:
        print(json.dumps(report_to_json(rep), indent=2))
    else:
        color = sys.stdout.isatty() and not env.get("NO_COLOR") and env.get("TERM") != "dumb"
        print("\n".join(render_report(rep, color=color)))
    return doctor_exit_code(rep)
