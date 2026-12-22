"""Install companion CLIs, save API keys and prove that each provider works.

Keys go into the Clogem key file (``core.keystore``), not into a shell startup file. Older
versions wrote a ``# >>> clogem setup >>>`` block into the user's shell file; setup moves those
keys across and offers to remove the block. Every function here takes the environment as a
parameter and defaults to the real ``os.environ`` (never to an empty one).
"""

from __future__ import annotations

import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from clogem.core import keystore
from clogem.core.paths import data_root, state_dir
from clogem.core.redact import mask_secret, redact_text
from clogem.services import legacy_env
from clogem.services.doctor import DoctorContext, ProviderStatus, check_provider

BEGIN = legacy_env.BEGIN
END = legacy_env.END

COMPANIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("codex", ("npm", "install", "-g", "@openai/codex")),
    ("gemini", ("npm", "install", "-g", "@google/gemini-cli")),
    ("claude", ("npm", "install", "-g", "@anthropic-ai/claude-code")),
    ("grok", ("bash", "-c", "curl -fsSL https://x.ai/cli/install.sh | bash")),
)
PACKAGES = {"codex": "@openai/codex", "gemini": "@google/gemini-cli", "claude": "@anthropic-ai/claude-code"}

# Tools the Clogem install itself needs, besides the companion CLIs.
HOST_TOOLS = ("git", "curl", "node", "npm")
MIN_NODE = 20

# Add a row here when a new provider needs a key. `clogem key <name>` picks it up.
API_KEYS: tuple[tuple[str, str, str], ...] = (
    ("gemini", "GEMINI_API_KEY", "Gemini"),
    ("claude", "ANTHROPIC_API_KEY", "Claude"),
    ("grok", "XAI_API_KEY", "Grok"),
    ("openai", "OPENAI_API_KEY", "OpenAI"),
)
QUICK_KEY_NAMES = {"GEMINI_API_KEY", "OPENAI_API_KEY"}

Say = Callable[[str], None]
InputFn = Callable[[str], str]
SecretFn = Callable[[str], str]
Which = Callable[[str], Optional[str]]


@dataclass
class CmdResult:
    code: int
    stderr: str = ""
    stdout: str = ""


Runner = Callable[[Sequence[str]], CmdResult]


# ------------------------------------------------------------------ host tools
_TABLE_CACHE: Dict[str, object] = {}


def host_table() -> Dict[str, object]:
    """The shared table of package names per package manager (also read by the npm launcher)."""
    if not _TABLE_CACHE:
        path = Path(__file__).resolve().parents[1] / "data" / "host_tools.json"
        _TABLE_CACHE.update(json.loads(path.read_text(encoding="utf-8")))
    return _TABLE_CACHE


def missing_companions(which: Which) -> list[str]:
    return [name for name, _cmd in COMPANIONS if not which(name)]


def missing_host_tools(which: Which) -> list[str]:
    return [name for name in HOST_TOOLS if not which(name)]


def _tool_keys(missing: Sequence[str]) -> list[str]:
    keys: list[str] = []
    for name in ("git", "curl"):
        if name in missing:
            keys.append(name)
    if "node" in missing or "npm" in missing:
        keys.append("node")
    return keys


def _find_manager(platform: str, which: Which) -> Optional[str]:
    table = host_table()
    order = table["order"].get("darwin" if platform == "darwin" else "linux", [])  # type: ignore[union-attr]
    for name in order:
        if name == "brew":
            if brew_executable(which):
                return name
        elif which(name):
            return name
    return None


def brew_executable(which: Which) -> Optional[str]:
    for candidate in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if Path(candidate).is_file():
            return candidate
    return which("brew")


def _effective_uid() -> int:
    return os.geteuid() if hasattr(os, "geteuid") else 1000


def linux_host_packages(missing: Sequence[str], manager: str = "apt-get") -> list[str]:
    mgr = host_table()["managers"][manager]  # type: ignore[index]
    pkgs: list[str] = []
    for key in _tool_keys(missing):
        pkgs.extend(mgr["packages"][key])
    return pkgs


def host_install_command(
    platform: str, missing: Sequence[str], which: Which, uid: Optional[int] = None
) -> Optional[tuple[str, ...]]:
    """OS package install for git, curl and Node, from the shared table.

    None when nothing is missing, no known package manager exists, or ``sudo`` is needed and not
    available. Root never gets ``sudo`` in front of the command.
    """
    if not missing or platform.startswith("win"):
        return None
    manager = _find_manager(platform, which)
    if manager is None:
        return None
    mgr = host_table()["managers"][manager]  # type: ignore[index]
    pkgs = linux_host_packages(missing, manager)
    if not pkgs:
        return None
    command = list(mgr["command"])
    if manager == "brew":
        command[0] = brew_executable(which) or "brew"
    elif mgr["sudo"] and (uid if uid is not None else _effective_uid()) != 0:
        if not which("sudo"):
            return None
        command.insert(0, "sudo")
    return (*command, *pkgs)


def host_install_hint(
    platform: str, missing: Sequence[str], which: Optional[Which] = None, uid: Optional[int] = None
) -> str:
    if platform.startswith("win"):
        return "Clogem runs on Linux, macOS and WSL. On Windows, install WSL (wsl --install) and run clogem inside it."
    if platform == "darwin":
        names = [{"node": "node"}.get(k, k) for k in _tool_keys(missing)]
        return "On a Mac, install them with Homebrew: brew install " + " ".join(names)
    which_fn = which or shutil.which
    manager = _find_manager(platform, which_fn) or "apt-get"
    pkgs = " ".join(linux_host_packages(missing, manager))
    base = " ".join(host_table()["managers"][manager]["command"])  # type: ignore[index]
    is_root = (uid if uid is not None else _effective_uid()) == 0
    if manager != "brew" and not is_root and not which_fn("sudo"):
        return f"sudo is not installed. Run this as root (or install sudo first):\n  {base} {pkgs}"
    prefix = "" if is_root else "sudo "
    return f"Install them with the system package manager, for example:\n  {prefix}{base} {pkgs}"


def node_too_old(version_text: str) -> bool:
    m = re.match(r"^v?(\d+)\.", (version_text or "").strip())
    return bool(m) and int(m.group(1)) < int(host_table()["min_node"])  # type: ignore[arg-type]


def node_guidance(version_text: str) -> str:
    return (
        f"Node {version_text.strip()} is older than Node {host_table()['min_node']}, which the Gemini CLI needs. "
        + str(host_table()["node_guidance"])
    )


def _default_node_version() -> str:
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (out.stdout or "").strip()


# ------------------------------------------------------------------ shell files (opt-in and legacy)
def shell_rc_path(home: Path, environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    shell = env.get("SHELL", "")
    if shell.endswith("zsh"):
        return home / ".zshrc"
    if shell.endswith("fish"):
        return home / ".config" / "fish" / "conf.d" / "clogem.fish"
    if shell.endswith("bash"):
        if sys.platform == "darwin" and not (home / ".bashrc").is_file():
            return home / ".bash_profile"
        return home / ".bashrc"
    if (home / ".zshrc").is_file():
        return home / ".zshrc"
    return home / ".bashrc"


def render_shell_block(values: Mapping[str, str], *, fish: bool = False) -> str:
    lines = [BEGIN]
    for key, value in values.items():
        if fish:
            lines.append(f"set -gx {key} {shlex.quote(value)}")
        else:
            lines.append(f"export {key}={shlex.quote(value)}")
    lines.append(END)
    return "\n".join(lines) + "\n"


def parse_shell_block(existing: str) -> dict[str, str]:
    return legacy_env.parse_block(existing)


def saved_shell_values(rc_path: Path) -> dict[str, str]:
    if not rc_path.is_file():
        return {}
    return parse_shell_block(rc_path.read_text(encoding="utf-8"))


def upsert_shell_block(existing: str, block: str) -> str:
    parts = legacy_env._split_block(existing)
    if parts is not None:
        pre, _old, post = parts
        if post.startswith("\n"):
            post = post[1:]
        return pre + block + post
    base = existing
    if base and not base.endswith("\n"):
        base += "\n"
    if base and not base.endswith("\n\n"):
        base += "\n"
    return base + block


def clogem_data_dir(home: Path, environ: Optional[Mapping[str, str]] = None) -> Path:
    return data_root(home, os.environ if environ is None else environ, sys.platform)


def mark_complete(home: Path, environ: Optional[Mapping[str, str]] = None, content: str = "ok") -> None:
    folder = clogem_data_dir(home, environ)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "setup-done").write_text(content + "\n", encoding="utf-8")


# ------------------------------------------------------------------ loading at start-up
_USER_BIN_CLIS = ("codex", "gemini", "claude", "grok")


def apply_saved_env(home: Optional[Path] = None, environ: Optional[Dict[str, str]] = None) -> keystore.LoadResult:
    """Load saved keys into this process. Variables that are already set always win.

    Order: the environment, the Clogem key file, then (until it has been migrated) a block an
    older setup left in a shell file. Setup and this loader both use the same key file, so the
    shell the user happens to run does not matter.
    """
    target = os.environ if environ is None else environ
    home = home or Path.home()
    result = keystore.load_into_environ(target, path=keystore.key_file_path(target, home))
    for key, value in legacy_env.merged_legacy_values(home).items():
        if value and not str(target.get(key, "")).strip():
            target[key] = value
    # Setup may have installed the CLIs into ~/.local (no sudo needed); find them without PATH edits.
    user_bin = home / ".local" / "bin"
    path_entries = (target.get("PATH") or "").split(os.pathsep)
    if (
        user_bin.is_dir()
        and str(user_bin) not in path_entries
        and any((user_bin / n).exists() for n in _USER_BIN_CLIS)
    ):
        target["PATH"] = os.pathsep.join([str(user_bin), *[p for p in path_entries if p]])
    return result


# ------------------------------------------------------------------ prompts
def _default_runner(cmd: Sequence[str]) -> CmdResult:
    """Run an install command with its output captured (it is written to the setup log)."""
    try:
        proc = subprocess.run(list(cmd), capture_output=True, text=True)
    except OSError as e:
        return CmdResult(127, str(e))
    return CmdResult(proc.returncode, proc.stderr or "", proc.stdout or "")


def _interactive_runner(cmd: Sequence[str]) -> CmdResult:
    """Run a command that needs the terminal (sign-in)."""
    try:
        return CmdResult(subprocess.run(list(cmd)).returncode)
    except OSError as e:
        return CmdResult(127, str(e))


def sys_is_tty() -> bool:
    return bool(sys.stdin.isatty())


def _yes_default(prompt: str, *, default: bool, assume_yes: bool, is_tty: bool, input_fn: InputFn) -> bool:
    if assume_yes:
        return True
    if not is_tty:
        return default
    answer = input_fn(f"{prompt} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    if not answer:
        return default
    return answer in {"y", "yes"}


def key_prompt(label: str, env_name: str, saved: Mapping[str, str]) -> str:
    if saved.get(env_name):
        return f"{label} API key (Enter to keep the saved key ending {saved[env_name][-4:]}): "
    extra = "; leave empty if you use grok login" if env_name == "XAI_API_KEY" else ""
    return f"{label} API key (typing is hidden; Enter to skip{extra}): "


def _read_key_file(path: str) -> Dict[str, str]:
    """Keys from a NAME=value file for unattended setup. ``-`` reads standard input."""
    if path == "-":
        lines = sys.stdin.read().splitlines()
    else:
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except OSError:
            return {}
    out: Dict[str, str] = {}
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            if name.strip() in keystore.ALLOWED_NAMES and value.strip():
                out[name.strip()] = value.strip().strip("'\"")
    return out


def _one_line(text: str) -> str:
    """The most useful single line of some tool output, with secrets and noise removed."""
    lines = [re.sub(r"^npm (?:ERR!|error|warn)\s*", "", ln.strip(), flags=re.I) for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    pick = None
    for pattern in (r"permission|denied", r"EACCES|EEXIST|ENOENT|ENOTFOUND|ETIMEDOUT|network|not found"):
        pick = next((ln for ln in lines if re.search(pattern, ln, re.I)), None)
        if pick:
            break
    return redact_text(pick or (lines[-1] if lines else "no details"))[:160]


def _prefix_is_writable(prefix: Optional[Path]) -> bool:
    if prefix is None:
        return True  # unknown: let npm report the problem
    probe = prefix
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return os.access(probe, os.W_OK)


def _default_prefix_probe() -> Optional[Path]:
    try:
        out = subprocess.run(["npm", "config", "get", "prefix"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (out.stdout or "").strip()
    return Path(text) if out.returncode == 0 and text else None


_STATE_WORDS = {
    "ready": "ready",
    "unverified": "ready (key present, not verified)",
    "missing": "missing",
    "not-signed-in": "installed but not signed in",
    "bad-key": "key rejected",
    "too-old": "installed but too old",
}


def run_setup(
    *,
    assume_yes: bool = False,
    key_file: Optional[str] = None,
    shell_rc: bool = False,
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    which: Optional[Which] = None,
    runner: Optional[Runner] = None,
    interactive_runner: Optional[Runner] = None,
    input_fn: Optional[InputFn] = None,
    secret_fn: Optional[SecretFn] = None,
    say: Optional[Say] = None,
    is_tty: Optional[bool] = None,
    platform: Optional[str] = None,
    npm_prefix_probe: Optional[Callable[[], Optional[Path]]] = None,
    doctor_ctx: Optional[Callable[[Mapping[str, str]], DoctorContext]] = None,
    node_version_fn: Optional[Callable[[], str]] = None,
) -> int:
    """Install missing CLIs, save keys, then check every provider. Returns a process exit code.

    0: the providers your roles need are working, or you chose to skip for now.
    1: something needed is still missing (the summary says what to run).
    130: cancelled with Ctrl-C or end of input.
    """
    speak = say or print
    try:
        return _run_setup(
            assume_yes=assume_yes, key_file=key_file, shell_rc=shell_rc, home=home or Path.home(),
            environ=dict(os.environ if environ is None else environ), which=which or shutil.which,
            runner=runner or _default_runner, interactive_runner=interactive_runner or runner or _interactive_runner,
            ask=input_fn or input, secret=secret_fn or getpass.getpass, speak=speak,
            tty=sys_is_tty() if is_tty is None else is_tty, platform=platform or sys.platform,
            prefix_probe=npm_prefix_probe or _default_prefix_probe, doctor_ctx=doctor_ctx,
            node_version_fn=node_version_fn or _default_node_version,
        )
    except (KeyboardInterrupt, EOFError):
        speak("")
        speak("Setup cancelled. Run clogem setup when you are ready.")
        return 130


def _run_setup(
    *, assume_yes, key_file, shell_rc, home, environ, which, runner, interactive_runner, ask, secret,
    speak, tty, platform, prefix_probe, doctor_ctx, node_version_fn,
) -> int:
    interactive = tty and not assume_yes
    kf = keystore.key_file_path(environ, home)
    log_path = state_dir(home, environ) / "logs" / "setup.log"

    speak("Clogem setup")
    speak("This installs provider CLIs that are missing, saves your API keys privately,")
    speak("then checks that each provider really works.")

    # ---- the tools Clogem itself needs
    missing_host = missing_host_tools(which)
    if missing_host:
        host_cmd = host_install_command(platform, missing_host, which)
        label = ", ".join(missing_host)
        if host_cmd and _yes_default(f"Install {label}?", default=False, assume_yes=assume_yes, is_tty=tty, input_fn=ask):
            if runner(host_cmd).code != 0:
                speak(f"Could not install {label}.")
                speak(host_install_hint(platform, missing_host))
        else:
            speak(f"Missing {label}.")
            speak(host_install_hint(platform, missing_host))

    node_text = node_version_fn()
    if node_too_old(node_text):
        speak("")
        speak(node_guidance(node_text))

    # ---- which kind of setup
    full = assume_yes
    if interactive:
        speak("")
        speak("Setup mode: [1] Quick (recommended): Codex, plus your Gemini key")
        speak("            [2] Full: also Claude Code and Grok, and the optional Gemini CLI")
        speak("            [3] Skip for now (run clogem setup later)")
        choice = ask("Setup mode, choose 1, 2 or 3 [1]: ").strip().lower()
        if choice in ("3", "s", "skip"):
            mark_complete(home, environ, "skipped")
            speak("Skipped. Run clogem setup when you are ready, or clogem doctor to see what is missing.")
            return 0
        full = choice in ("2", "f", "full")

    # ---- keys from an older setup
    saved = keystore.read_values(kf)
    legacy = legacy_env.legacy_blocks(home)
    moved = False
    for path, values in legacy.items():
        usable = {k: v for k, v in legacy_env.usable_values(values).items() if k not in saved}
        for name, value in usable.items():
            keystore.set_value(name, value, path=kf)
            saved[name] = value
            moved = True
        speak(f"Found keys saved by an older Clogem in {path}.")
        if _yes_default(
            f"Remove the old block from {path}? A backup is kept.", default=True, assume_yes=assume_yes,
            is_tty=tty, input_fn=ask,
        ):
            backup = legacy_env.remove_block(path)
            speak(f"Removed it. Backup: {backup}")
    if moved:
        speak(f"Moved those keys into {kf}.")

    # ---- keys (hidden input; environment and --key-file for unattended runs)
    provided = _read_key_file(key_file) if key_file else {}
    rows = [r for r in API_KEYS if full or r[1] in QUICK_KEY_NAMES]
    if interactive:
        speak("")
        speak("API keys are saved in a private file only you can read; they are never shown again.")
    for _name, env_name, label in rows:
        if interactive:
            entered = secret(key_prompt(label, env_name, saved)).strip()
        else:
            entered = provided.get(env_name) or str(environ.get(env_name, "")).strip()
            if entered and saved.get(env_name) == entered:
                entered = ""
        if entered:
            keystore.set_value(env_name, entered, path=kf)
            saved[env_name] = entered
    have_gemini_key = any(
        saved.get(n) or str(environ.get(n, "")).strip() for n in ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    if have_gemini_key and "CLOGEM_GEMINI_BACKEND" not in saved and not environ.get("CLOGEM_GEMINI_BACKEND"):
        keystore.set_value("CLOGEM_GEMINI_BACKEND", "sdk", path=kf)
        saved["CLOGEM_GEMINI_BACKEND"] = "sdk"
    if kf.exists():
        speak(f"Keys are saved in {kf}.")

    # ---- which CLIs to install
    wanted: List[str] = ["codex"]
    if full:
        wanted += ["claude", "grok"]
    if full and not (assume_yes and have_gemini_key):
        want_gemini_cli = _yes_default(
            "Install the optional Gemini CLI (only for Code Assist or enterprise accounts)?",
            default=not have_gemini_key, assume_yes=assume_yes, is_tty=tty, input_fn=ask,
        )
    else:
        want_gemini_cli = not full and not have_gemini_key
    if want_gemini_cli:
        wanted.insert(1, "gemini")

    for n in wanted:
        if which(n):
            speak(f"{n}: already installed")
    to_install = [n for n in wanted if not which(n)]
    failures: List[str] = []
    if to_install:
        if tty and not assume_yes:
            speak("")
            speak("These will be installed: " + ", ".join(f"{n} ({PACKAGES.get(n, 'x.ai installer')})" for n in to_install))
            if not full and have_gemini_key:
                speak("Gemini uses your API key, so its CLI is not installed.")
        if _yes_default(
            "Install them now?" if len(to_install) > 1 else f"Install {to_install[0]} now?",
            default=True, assume_yes=assume_yes, is_tty=tty, input_fn=ask,
        ):
            for name in to_install:
                if not _install(
                    name, home=home, runner=runner, ask=ask, tty=tty, assume_yes=assume_yes,
                    prefix_probe=prefix_probe, speak=speak, log_path=log_path,
                ):
                    failures.append(name)
        else:
            speak("Skipped installing: " + ", ".join(to_install))

    # ---- sign in
    if which("codex") and interactive:
        probe_ctx = _make_ctx(doctor_ctx, environ, saved, which, home)
        if check_provider("codex", probe_ctx).state == "not-signed-in" and _yes_default(
            "Start codex login now?", default=True, assume_yes=False, is_tty=tty, input_fn=ask
        ):
            interactive_runner(("codex", "login"))
    if which("grok") and interactive and full and _yes_default(
        "Start grok sign-in now?", default=False, assume_yes=False, is_tty=tty, input_fn=ask
    ):
        interactive_runner(("grok",))

    # ---- opt-in: also export the keys from the shell
    if shell_rc and saved:
        rc = shell_rc_path(home, environ)
        block = render_shell_block(dict(saved), fish=rc.suffix == ".fish")
        existing = rc.read_text(encoding="utf-8") if rc.is_file() else ""
        rc.parent.mkdir(parents=True, exist_ok=True)
        new_file = not rc.exists()
        rc.write_text(upsert_shell_block(existing, block), encoding="utf-8")
        if new_file:
            os.chmod(rc, 0o600)
        speak(f"Also exported the keys from {rc}. Open a new terminal so they load.")

    # ---- prove it works
    speak("")
    speak("Checking each provider")
    ctx = _make_ctx(doctor_ctx, environ, saved, which, home)
    required = _required_providers(environ)
    checked = ["codex", "gemini"] + (["claude", "grok"] if full else [])
    usable_required = True
    for name in checked:
        st: ProviderStatus = check_provider(name, ctx)
        speak(f"  {name}: {_STATE_WORDS.get(st.state, st.state)}")
        if not st.usable:
            if st.detail:
                speak(f"      {st.detail}")
            if st.fix:
                speak(f"      fix: {st.fix}")
            if name in required:
                usable_required = False
    if usable_required:
        mark_complete(home, environ)
        speak("Setup finished. Run clogem to start.")
        return 0
    for name in failures:
        speak(f"{name} did not install. Details: {log_path}")
    speak("Setup is not finished. Fix the items above, then run clogem setup again, or clogem doctor for the full picture.")
    return 1


def _required_providers(environ: Mapping[str, str]) -> set:
    from clogem.providers.role_mapping import DEFAULT_ROLE_PROVIDER_MAP, parse_role_provider_map_env

    try:
        explicit = parse_role_provider_map_env(environ.get("CLOGEM_ROLE_PROVIDER_MAP", ""))
    except ValueError:
        explicit = {}
    roles = dict(DEFAULT_ROLE_PROVIDER_MAP)
    roles.update(explicit)
    # Grok is the default planner, but Clogem falls back to Codex when it is missing.
    return {p for r, p in roles.items() if not (p == "grok" and r not in explicit)}


def _make_ctx(factory, environ, saved, which, home) -> DoctorContext:
    env_now = dict(environ)
    for k, v in saved.items():
        env_now.setdefault(k, v)
    if factory is not None:
        return factory(env_now)
    offline = str(environ.get("CLOGEM_DOCTOR_OFFLINE", "")).strip().lower() in ("1", "true", "yes", "on")
    return DoctorContext(environ=env_now, which=which, home=home, offline=offline)


def _install(name, *, home, runner, ask, tty, assume_yes, prefix_probe, speak, log_path) -> bool:
    cmd = dict(COMPANIONS)[name]
    user_prefix = False
    if cmd[0] == "npm":
        prefix = prefix_probe()
        if not _prefix_is_writable(prefix):
            target = home / ".local"
            speak(f"npm cannot write to its global folder ({prefix}).")
            use_user = _yes_default(
                f"Install into your user folder ({target}) instead? No sudo needed.", default=True,
                assume_yes=assume_yes, is_tty=tty, input_fn=ask,
            )
            if not use_user:
                speak("To install it yourself, either:")
                speak(f"  sudo npm install -g {PACKAGES[name]}")
                speak("  or use a Node version manager such as nvm (https://github.com/nvm-sh/nvm), which needs no sudo")
                return False
            cmd = (*cmd[:3], "--prefix", str(target), *cmd[3:])
            user_prefix = True
    speak(f"Installing {name}...")
    result = runner(cmd)
    _append_log(log_path, cmd, result)
    if result.code != 0:
        speak(f"{name} could not be installed: {_one_line(result.stderr or result.stdout)}")
        speak(f"Full output: {log_path}")
        if name in PACKAGES and not user_prefix and re.search(r"EACCES|permission", result.stderr + result.stdout, re.I):
            speak(f"You can retry with: sudo npm install -g {PACKAGES[name]}")
        elif name == "grok":
            speak("You can retry with: curl -fsSL https://x.ai/cli/install.sh | bash")
        return False
    if user_prefix:
        bin_dir = home / ".local" / "bin"
        speak(f"Installed into {bin_dir}. Clogem finds it there; to use {name} yourself, add it to PATH:")
        speak(f'  export PATH="{bin_dir}:$PATH"')
    return True


def _append_log(path: Path, cmd: Sequence[str], result: CmdResult) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] $ {' '.join(cmd)}\nexit {result.code}\n")
            f.write(redact_text((result.stdout or "") + (result.stderr or "")))
            f.write("\n")
        os.chmod(path, 0o600)
    except OSError:
        pass


# ------------------------------------------------------------------ clogem key
def run_key(
    name: Optional[str] = None,
    *,
    home: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    input_fn: Optional[InputFn] = None,
    secret_fn: Optional[SecretFn] = None,
    say: Optional[Say] = None,
    is_tty: Optional[bool] = None,
) -> int:
    """Save one provider API key without reinstalling the other tools."""
    home = home or Path.home()
    env = dict(os.environ if environ is None else environ)
    ask = input_fn or input
    secret = secret_fn or getpass.getpass
    speak = say or print
    tty = sys_is_tty() if is_tty is None else is_tty
    kf = keystore.key_file_path(env, home)
    known = {item[0]: item for item in API_KEYS}
    saved = keystore.read_values(kf)

    try:
        chosen = (name or "").strip().lower()
        if not chosen:
            speak("API keys")
            for key_name, env_name, _label in API_KEYS:
                if saved.get(env_name):
                    state = f"saved ({mask_secret(saved[env_name])})"
                elif str(env.get(env_name, "")).strip():
                    state = f"set in the environment ({mask_secret(env[env_name])})"
                else:
                    state = "not set"
                speak(f"  {key_name}: {state}")
            if not tty:
                speak("Name one key, for example: clogem key gemini")
                return 2
            chosen = ask("Which key? ").strip().lower()

        row = known.get(chosen)
        if row is None:
            speak(f"Unknown key {chosen!r}. Use one of: {', '.join(item[0] for item in API_KEYS)}.")
            return 2

        _key_name, env_name, label = row
        if tty:
            entered = secret(key_prompt(label, env_name, saved)).strip()
        else:
            entered = ask("").strip()  # a pipe: echo $KEY | clogem key openai
        if not entered:
            speak("Key unchanged.")
            return 0
        keystore.set_value(env_name, entered, path=kf)
        if env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and "CLOGEM_GEMINI_BACKEND" not in saved:
            keystore.set_value("CLOGEM_GEMINI_BACKEND", "sdk", path=kf)
    except (KeyboardInterrupt, EOFError):
        speak("")
        speak("Cancelled. Nothing was saved.")
        return 130
    speak(f"Saved {chosen} ({mask_secret(entered)}) in {kf}. It is used the next time you start clogem.")
    return 0
