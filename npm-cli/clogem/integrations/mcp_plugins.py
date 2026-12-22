from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import queue
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from clogem.core.config import Settings
from clogem.safety.child_env import mcp_plugin_env


@dataclass
class MCPPluginSpec:
    name: str
    cmd: str
    args: List[str]
    env: Dict[str, str]
    timeout_sec: int = 60
    # Names of variables to copy from Clogem's own environment (secrets are otherwise withheld).
    env_pass: List[str] = field(default_factory=list)


def _frame(body: bytes) -> bytes:
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def _read_one_message_blocking(stream) -> Optional[Dict[str, Any]]:
    header = b""
    while True:
        chunk = stream.read(1)
        if not chunk:
            return None
        header += chunk
        if header.endswith(b"\r\n\r\n"):
            break
        if len(header) > 65536:
            raise OSError("MCP: header too large")
    m = re.match(rb"Content-Length:\s*(\d+)\s*", header, re.I)
    if not m:
        raise OSError(f"MCP: bad header: {header[:200]!r}")
    n = int(m.group(1))
    body = stream.read(n)
    if len(body) != n:
        return None
    return json.loads(body.decode("utf-8"))


def _read_one_message(stream, timeout_sec: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """
    Read one MCP message with an optional timeout.
    Uses a worker thread so timeout can still fire if stream.read() blocks.
    """
    if timeout_sec is None:
        return _read_one_message_blocking(stream)

    q: "queue.Queue[Tuple[str, Any]]" = queue.Queue(maxsize=1)

    def _worker() -> None:
        try:
            q.put(("ok", _read_one_message_blocking(stream)))
        except Exception as e:  # noqa: BLE001
            q.put(("err", e))

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    try:
        kind, payload = q.get(timeout=max(0.0, float(timeout_sec)))
    except queue.Empty as e:
        raise TimeoutError("MCP read timeout") from e
    if kind == "err":
        raise payload
    return payload


def _write_message(proc: subprocess.Popen, obj: Dict[str, Any]) -> None:
    raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    proc.stdin.write(_frame(raw))
    proc.stdin.flush()


def _load_specs_from_env() -> Dict[str, MCPPluginSpec]:
    settings = Settings.from_env()
    raw = settings.mcp_plugins_json
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, MCPPluginSpec] = {}
    for name, cfg in data.items():
        if not isinstance(name, str) or not isinstance(cfg, dict):
            continue
        cmd = str(cfg.get("cmd", "")).strip()
        if not cmd:
            continue
        args_raw = str(cfg.get("args", "")).strip()
        args = shlex.split(args_raw, posix=os.name != "nt") if args_raw else []
        env = cfg.get("env", {})
        if not isinstance(env, dict):
            env = {}
        timeout = int(cfg.get("timeout_sec", 60))
        raw_pass = cfg.get("env_pass", [])
        env_pass = [str(x).strip() for x in raw_pass if str(x).strip()] if isinstance(raw_pass, list) else []
        out[name] = MCPPluginSpec(
            name, cmd, args, {str(k): str(v) for k, v in env.items()}, timeout, env_pass
        )
    return out


def _load_builtin_specs() -> Dict[str, MCPPluginSpec]:
    # Enable by setting *_CMD and optional *_ARGS env vars.
    builtins = {
        "jira": ("CLOGEM_MCP_JIRA_CMD", "CLOGEM_MCP_JIRA_ARGS"),
        "sentry": ("CLOGEM_MCP_SENTRY_CMD", "CLOGEM_MCP_SENTRY_ARGS"),
        "datadog": ("CLOGEM_MCP_DATADOG_CMD", "CLOGEM_MCP_DATADOG_ARGS"),
        "dbschema": ("CLOGEM_MCP_DBSCHEMA_CMD", "CLOGEM_MCP_DBSCHEMA_ARGS"),
    }
    settings = Settings.from_env()
    out: Dict[str, MCPPluginSpec] = {}
    for name, (k_cmd, k_args) in builtins.items():
        cmd = (os.environ.get(k_cmd) or "").strip()
        if not cmd:
            continue
        args_raw = (os.environ.get(k_args) or "").strip()
        args = shlex.split(args_raw, posix=os.name != "nt") if args_raw else []
        timeout = max(20, int(settings.mcp_timeout_sec))
        pass_raw = os.environ.get(f"CLOGEM_MCP_{name.upper()}_ENV") or ""
        env_pass = [x.strip() for x in pass_raw.replace(",", " ").split() if x.strip()]
        out[name] = MCPPluginSpec(
            name=name, cmd=cmd, args=args, env={}, timeout_sec=timeout, env_pass=env_pass
        )
    return out


def load_registry() -> Dict[str, MCPPluginSpec]:
    reg: Dict[str, MCPPluginSpec] = {}
    reg.update(_load_builtin_specs())
    reg.update(_load_specs_from_env())
    return reg


def command_hash(spec: MCPPluginSpec) -> str:
    """Identity of what would run: command, arguments and which variables it receives.

    Variable values are left out so rotating a token does not ask for trust again.
    """
    payload = json.dumps(
        [spec.cmd, list(spec.args), sorted(spec.env or {}), sorted(spec.env_pass or [])],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _trust_store():
    from clogem.core.paths import state_dir
    from clogem.state.trust import TrustStore

    return TrustStore(os.path.join(str(state_dir()), "trust.json"))


def is_trusted(spec: MCPPluginSpec) -> bool:
    try:
        return _trust_store().is_mcp_trusted(spec.name, command_hash(spec))
    except OSError:
        return False


def trust_plugin(spec: MCPPluginSpec) -> None:
    _trust_store().trust_mcp(spec.name, command_hash(spec))


def unpinned_warning(spec: MCPPluginSpec) -> str:
    """A note when the plugin downloads whatever the newest version is each time it starts."""
    base = os.path.basename(spec.cmd).lower()
    if base in ("npx", "npx.cmd", "pnpx", "bunx", "uvx"):
        pkgs = [a for a in spec.args if not a.startswith("-")]
        if pkgs and not re.search(r"@[^/@]*\d", pkgs[0].lstrip("@")):
            return f"{spec.cmd} fetches the latest {pkgs[0]} on every start; pin a version (name@1.2.3)."
    return ""


def _untrusted_message(name: str) -> str:
    return (
        f"MCP plugin '{name}' is not trusted. Check its command with /mcp/plugins, then run "
        f"/mcp/trust {name} to allow it."
    )


def _start_plugin(spec: MCPPluginSpec) -> Tuple[Optional[subprocess.Popen], str]:
    if not shutil.which(spec.cmd) and not os.path.isfile(spec.cmd):
        return None, f"command not found: {spec.cmd}"
    env = mcp_plugin_env(spec.env, spec.env_pass)
    try:
        proc = subprocess.Popen(
            [spec.cmd] + list(spec.args),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=False,
            bufsize=0,
        )
        return proc, ""
    except OSError as e:
        return None, str(e)


def _initialize(proc: subprocess.Popen, timeout_sec: int) -> Tuple[bool, str]:
    next_id = 1
    _write_message(
        proc,
        {
            "jsonrpc": "2.0",
            "id": next_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "clogem", "version": "0.1"},
            },
        },
    )
    init_id = next_id
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_sec:
        remaining = timeout_sec - (time.monotonic() - t0)
        if remaining <= 0:
            break
        try:
            msg = _read_one_message(proc.stdout, timeout_sec=remaining)
        except TimeoutError:
            break
        if msg is None:
            break
        if msg.get("id") == init_id and "result" in msg:
            _write_message(
                proc, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
            )
            return True, ""
        if msg.get("id") == init_id and msg.get("error"):
            return False, str(msg.get("error"))
    return False, "initialize timeout/no response"


def _call_jsonrpc(proc: subprocess.Popen, method: str, params: Dict[str, Any], timeout_sec: int) -> Tuple[bool, Any, str]:
    req_id = int(time.time() * 1000) % 100000000
    _write_message(proc, {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_sec:
        remaining = timeout_sec - (time.monotonic() - t0)
        if remaining <= 0:
            break
        try:
            msg = _read_one_message(proc.stdout, timeout_sec=remaining)
        except TimeoutError:
            break
        if msg is None:
            break
        if msg.get("method"):
            continue
        if msg.get("id") != req_id:
            continue
        if msg.get("error"):
            return False, None, str(msg.get("error"))
        return True, msg.get("result"), ""
    return False, None, "tools response timeout/no response"


def _close_proc(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def list_plugins() -> List[str]:
    return sorted(load_registry().keys())


def list_tools(plugin_name: str) -> Tuple[bool, str]:
    reg = load_registry()
    spec = reg.get(plugin_name)
    if not spec:
        return False, f"Unknown plugin: {plugin_name}"
    if not is_trusted(spec):
        return False, _untrusted_message(plugin_name)
    proc, err = _start_plugin(spec)
    if not proc:
        return False, err
    try:
        ok, detail = _initialize(proc, spec.timeout_sec)
        if not ok:
            return False, detail
        ok, result, detail = _call_jsonrpc(proc, "tools/list", {}, spec.timeout_sec)
        if not ok:
            return False, detail
        tools = []
        for t in (result or {}).get("tools", []) if isinstance(result, dict) else []:
            if isinstance(t, dict):
                nm = str(t.get("name", "")).strip()
                ds = str(t.get("description", "")).strip()
                if nm:
                    tools.append(f"- {nm}: {ds}" if ds else f"- {nm}")
        return True, "\n".join(tools) if tools else "(no tools reported)"
    finally:
        _close_proc(proc)


def call_tool(plugin_name: str, tool_name: str, args_obj: Dict[str, Any]) -> Tuple[bool, str]:
    reg = load_registry()
    spec = reg.get(plugin_name)
    if not spec:
        return False, f"Unknown plugin: {plugin_name}"
    if not is_trusted(spec):
        return False, _untrusted_message(plugin_name)
    proc, err = _start_plugin(spec)
    if not proc:
        return False, err
    err_chunks: List[bytes] = []

    def _drain_stderr() -> None:
        if proc and proc.stderr:
            for line in iter(proc.stderr.readline, b""):
                err_chunks.append(line)

    t_err = threading.Thread(target=_drain_stderr, daemon=True)
    t_err.start()
    try:
        ok, detail = _initialize(proc, spec.timeout_sec)
        if not ok:
            return False, detail
        ok, result, detail = _call_jsonrpc(
            proc,
            "tools/call",
            {"name": tool_name, "arguments": args_obj or {}},
            spec.timeout_sec,
        )
        if not ok:
            return False, detail
        if isinstance(result, dict):
            c = result.get("content")
            if isinstance(c, list):
                texts: List[str] = []
                for block in c:
                    if isinstance(block, dict) and isinstance(block.get("text"), str):
                        texts.append(block["text"])
                if texts:
                    return True, "\n".join(texts).strip()
        return True, json.dumps(result, ensure_ascii=False, indent=2)
    finally:
        _close_proc(proc)
        t_err.join(timeout=0.5)
