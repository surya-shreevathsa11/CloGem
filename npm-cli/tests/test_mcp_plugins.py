import json
import time

import pytest

from clogem.integrations.mcp_plugins import _read_one_message, load_registry


def test_mcp_registry_from_json_env(monkeypatch):
    cfg = {
        "jira": {"cmd": "npx", "args": "-y jira-mcp", "timeout_sec": 42},
        "sentry": {"cmd": "python", "args": "-m sentry_mcp"},
    }
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", json.dumps(cfg))
    reg = load_registry()
    assert "jira" in reg
    assert reg["jira"].cmd == "npx"
    assert reg["jira"].timeout_sec == 42
    assert reg["sentry"].cmd == "python"


def test_mcp_builtin_alias_from_env(monkeypatch):
    monkeypatch.delenv("CLOGEM_MCP_PLUGINS_JSON", raising=False)
    monkeypatch.setenv("CLOGEM_MCP_JIRA_CMD", "npx")
    monkeypatch.setenv("CLOGEM_MCP_JIRA_ARGS", "-y jira-mcp")
    reg = load_registry()
    assert "jira" in reg
    assert reg["jira"].cmd == "npx"
    assert "jira-mcp" in " ".join(reg["jira"].args)


def test_mcp_read_one_message_timeout_on_blocking_stream():
    class _BlockingStream:
        def read(self, _n):
            time.sleep(0.2)
            return b""

    t0 = time.monotonic()
    with pytest.raises(TimeoutError):
        _read_one_message(_BlockingStream(), timeout_sec=0.05)
    assert time.monotonic() - t0 < 0.2



# ---- environment, trust and context (#84, #91) ----
import json as _json
import sys

from clogem.integrations import mcp_plugins as mp
from clogem.state.trust import TrustStore


def _store():
    from clogem.core.paths import state_dir

    return TrustStore(str(state_dir() / "trust.json"))


def _spec(env=None, env_pass=None, cmd="jira-mcp", args=None):
    return mp.MCPPluginSpec("jira", cmd, args or ["--x"], env or {}, 20, env_pass or [])


def test_command_hash_changes_with_command_args_and_env_names():
    base = mp.command_hash(_spec())
    assert base == mp.command_hash(_spec())
    assert base != mp.command_hash(_spec(cmd="other"))
    assert base != mp.command_hash(_spec(args=["--y"]))
    assert base != mp.command_hash(_spec(env={"TOKEN": "x"}))
    assert base != mp.command_hash(_spec(env_pass=["JIRA_TOKEN"]))
    # values are not part of the hash, so rotating a token does not need re-trust
    assert mp.command_hash(_spec(env={"A": "1"})) == mp.command_hash(_spec(env={"A": "2"}))


def test_untrusted_plugin_is_never_started(monkeypatch):
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", _json.dumps({"jira": {"cmd": sys.executable, "args": "-c pass"}}))
    started = []
    monkeypatch.setattr(mp, "_start_plugin", lambda spec: started.append(spec) or (None, "x"))
    for ok, msg in (mp.list_tools("jira"), mp.call_tool("jira", "t", {})):
        assert not ok and "/mcp/trust jira" in msg
    assert started == []


def test_trusting_then_changing_the_command_requires_trust_again(monkeypatch):
    cfg = {"jira": {"cmd": sys.executable, "args": "-c pass"}}
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", _json.dumps(cfg))
    spec = mp.load_registry()["jira"]
    assert not mp.is_trusted(spec)
    mp.trust_plugin(spec)
    assert mp.is_trusted(mp.load_registry()["jira"])
    cfg["jira"]["args"] = "-c print(1)"
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", _json.dumps(cfg))
    assert not mp.is_trusted(mp.load_registry()["jira"])


def test_plugin_process_gets_scrubbed_env_plus_declared_and_passed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak")
    monkeypatch.setenv("JIRA_TOKEN", "jt-pass")
    monkeypatch.setenv("OTHER_TOKEN", "ot-leak")
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", "{}")
    script = "import os,json;print(json.dumps({k:os.environ.get(k) for k in ['OPENAI_API_KEY','JIRA_TOKEN','OTHER_TOKEN','DECLARED','CLOGEM_MCP_PLUGINS_JSON']}))"
    spec = mp.MCPPluginSpec("p", sys.executable, ["-c", script], {"DECLARED": "d"}, 20, ["JIRA_TOKEN"])
    proc, err = mp._start_plugin(spec)
    assert proc, err
    out, _ = proc.communicate(timeout=20)
    got = _json.loads(out.decode())
    assert got == {"OPENAI_API_KEY": None, "JIRA_TOKEN": "jt-pass", "OTHER_TOKEN": None, "DECLARED": "d", "CLOGEM_MCP_PLUGINS_JSON": None}


def test_json_spec_reads_env_pass_list(monkeypatch):
    monkeypatch.setenv("CLOGEM_MCP_PLUGINS_JSON", _json.dumps({"j": {"cmd": "x", "env_pass": ["A_TOKEN", "B"]}}))
    assert mp.load_registry()["j"].env_pass == ["A_TOKEN", "B"]


def test_builtin_alias_reads_env_pass_from_its_own_variable(monkeypatch):
    monkeypatch.delenv("CLOGEM_MCP_PLUGINS_JSON", raising=False)
    monkeypatch.setenv("CLOGEM_MCP_JIRA_CMD", "jira-mcp")
    monkeypatch.setenv("CLOGEM_MCP_JIRA_ENV", "JIRA_TOKEN, JIRA_URL")
    assert mp.load_registry()["jira"].env_pass == ["JIRA_TOKEN", "JIRA_URL"]


def test_unpinned_npx_is_flagged():
    assert mp.unpinned_warning(_spec(cmd="npx", args=["-y", "jira-mcp"]))
    assert not mp.unpinned_warning(_spec(cmd="npx", args=["-y", "jira-mcp@1.2.3"]))
    assert not mp.unpinned_warning(_spec(cmd="/usr/bin/jira-mcp"))


def _fake_registry(monkeypatch, names=("jira",)):
    specs = {n: _spec() for n in names}
    for n, s in specs.items():
        s.name = n
    monkeypatch.setattr(mp, "load_registry", lambda: specs)
    return specs


def test_context_only_calls_trusted_plugins_and_labels_output(monkeypatch):
    from clogem.context.mcp_context import gather_mcp_context

    specs = _fake_registry(monkeypatch)
    calls = []
    monkeypatch.setattr(mp, "call_tool", lambda n, t, a: calls.append((n, t, a)) or (True, "ISSUE BODY"))
    assert gather_mcp_context("fix ABC-12", None) == "" and calls == []
    mp.trust_plugin(specs["jira"])
    block = gather_mcp_context("fix ABC-12", None)
    assert calls and "ISSUE BODY" in block
    assert "untrusted" in block.lower()
