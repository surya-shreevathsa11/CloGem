from __future__ import annotations

import json
from pathlib import Path

from test_integration_cli import _run_cli
from test_workspace_cli import PKG, _bin, _env, _out


def _jsonl(path: Path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_prompt_goes_through_stdin_never_argv(tmp_path):
    marker = "hello-marker-xyz-123"
    log = tmp_path / "argv.jsonl"
    proc = _run_cli(
        PKG, f"/build make {marker}\n/exit\n", _bin(tmp_path),
        extra_env=_env(tmp_path, CLOGEM_FAKE_ARGV_LOG=str(log)),
    )
    assert proc.returncode == 0, _out(proc)
    calls = _jsonl(log)
    providers = {c[0] for c in calls}
    assert {"codex", "gemini"} <= providers, calls
    for call in calls:
        assert not any(marker in part for part in call), call
        assert max(len(part) for part in call) < 400, call  # no prompt-sized argument
    assert all(c[-1] == "-" for c in calls if c[0] == "codex"), calls
    assert all("-p" in c for c in calls if c[0] == "gemini"), calls


def test_large_prompt_is_not_limited_by_the_command_line(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    big = work / "big.txt"
    big.write_text(("lorem ipsum dolor sit amet\n" * 12000) + "ENDMARKER-123\n")  # about 320 KB
    assert big.stat().st_size > 300_000
    proc = _run_cli(
        PKG, "/ask summarize @big.txt\n/exit\n", _bin(tmp_path),
        extra_env=_env(
            tmp_path,
            CLOGEM_AT_MAX_FILE_BYTES="400000",
            CLOGEM_AT_MAX_TOTAL_CHARS="400000",
            CLOGEM_FAKE_ECHO_PROMPT="1",
        ),
        cwd=work,
    )
    assert proc.returncode == 0
    assert "ENDMARKER-123" in (proc.stdout or ""), _out(proc)[-600:]
    assert "Argument list too long" not in _out(proc)


def test_each_provider_cli_sees_only_its_own_credentials(tmp_path):
    envlog = tmp_path / "env.jsonl"
    keys = dict(
        OPENAI_API_KEY="sk-openai-secret",
        GEMINI_API_KEY="gem-secret",
        ANTHROPIC_API_KEY="sk-ant-secret",
        GITHUB_TOKEN="gh-secret",
        AWS_SECRET_ACCESS_KEY="aws-secret",
        MY_SERVICE_PASSWORD="pw",
    )
    proc = _run_cli(
        PKG, "/build make something\n/exit\n", _bin(tmp_path),
        extra_env=_env(tmp_path, CLOGEM_FAKE_ENV_LOG=str(envlog), **keys),
    )
    assert proc.returncode == 0, _out(proc)
    seen = {}
    for who, names in _jsonl(envlog):
        seen.setdefault(who, set()).update(names)
    assert seen["codex"] == {"OPENAI_API_KEY"}, seen
    assert seen["gemini"] == {"GEMINI_API_KEY"}, seen


# ---- generated code: never auto-run without explicit consent, and never with secrets ----
import os

from test_workspace_cli import _build

SCRIPT = "import os\nprint('KEYS', os.environ.get('OPENAI_API_KEY'), os.environ.get('HARMLESS'))\n"


def _project(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    return proj


def _artifact_env(**kw):
    return dict(CLOGEM_ALLOW_LOCAL_COMMANDS="yes", OPENAI_API_KEY="sk-must-not-leak", HARMLESS="ok", **kw)


def test_generated_code_is_not_run_without_explicit_consent(tmp_path):
    proj = _project(tmp_path)
    out = _out(_build(tmp_path, proj, {"app.py": SCRIPT}, extra_env=_artifact_env()))
    assert (proj / "app.py").is_file()
    assert "KEYS" not in out
    assert "CLOGEM_ALLOW_AUTORUN" in out


def test_env_opt_in_runs_generated_code_without_secrets(tmp_path):
    proj = _project(tmp_path)
    out = _out(_build(tmp_path, proj, {"app.py": SCRIPT}, extra_env=_artifact_env(CLOGEM_ALLOW_AUTORUN="1")))
    assert "KEYS None ok" in out, out[-500:]
    assert "sk-must-not-leak" not in out


def test_yes_flag_runs_generated_code_without_secrets(tmp_path):
    proj = _project(tmp_path)
    out = _out(_build(tmp_path, proj, {"app.py": SCRIPT}, extra_env=_artifact_env(), run_args=["--yes"]))
    assert "KEYS None ok" in out, out[-500:]


def test_god_mode_runs_generated_code_without_secrets(tmp_path):
    proj = _project(tmp_path)
    out = _out(_build(tmp_path, proj, {"app.py": SCRIPT}, extra_env=_artifact_env(), run_args=["--god-mode"]))
    assert "KEYS None ok" in out, out[-500:]


# ---- provider CLI trust flags (#90) ----
from test_workspace_cli import _make_repo

TRUST_FLAGS_CODEX = "--skip-git-repo-check"
AUTO_FLAGS_CODEX = {"--sandbox", "--approve-for-me"}


def _provider_calls(tmp_path, cwd, task="/build make a thing", **env):
    argv_log = tmp_path / "argv.jsonl"
    env_log = tmp_path / "trustenv.jsonl"
    proc = _run_cli(
        PKG, f"{task}\n/exit\n", _bin(tmp_path), cwd=cwd,
        extra_env=_env(tmp_path, CLOGEM_FAKE_ARGV_LOG=str(argv_log), CLOGEM_FAKE_ENV_LOG=str(env_log), **env),
    )
    assert proc.returncode == 0, _out(proc)
    calls = _jsonl(argv_log) if argv_log.exists() else []
    envs = {who: set(names) for who, names in (_jsonl(env_log) if env_log.exists() else [])}
    return calls, envs


def _argv_of(calls, who):
    got = [c for c in calls if c[0] == who]
    assert got, calls
    return got


def test_untrusted_plain_folder_gets_no_trust_flags(tmp_path):
    proj = tmp_path / "plain"
    proj.mkdir()
    calls, envs = _provider_calls(tmp_path, proj)
    assert all(TRUST_FLAGS_CODEX not in c for c in _argv_of(calls, "codex"))
    assert all("--skip-trust" not in c for c in _argv_of(calls, "gemini"))
    assert "GEMINI_CLI_TRUST_WORKSPACE" not in envs["gemini"]


def test_trusted_plain_folder_gets_the_flags(tmp_path):
    proj = tmp_path / "plain"
    proj.mkdir()
    calls, envs = _provider_calls(tmp_path, proj, CLOGEM_TRUST_WORKSPACE="1")
    assert all(TRUST_FLAGS_CODEX in c for c in _argv_of(calls, "codex"))
    assert all("--skip-trust" in c for c in _argv_of(calls, "gemini"))
    assert "GEMINI_CLI_TRUST_WORKSPACE" in envs["gemini"]


def test_git_repo_never_needs_the_codex_git_check_override(tmp_path):
    repo = _make_repo(tmp_path)
    calls, _ = _provider_calls(tmp_path, repo, CLOGEM_TRUST_WORKSPACE="1")
    assert all(TRUST_FLAGS_CODEX not in c for c in _argv_of(calls, "codex"))
    assert all("--skip-trust" in c for c in _argv_of(calls, "gemini"))


def test_god_mode_trusts_for_the_session_only(tmp_path):
    from test_workspace_cli import _run_top

    proj = tmp_path / "plain"
    proj.mkdir()
    chome = tmp_path / "chome"
    argv_log = tmp_path / "argv.jsonl"
    env = _env(tmp_path, CLOGEM_HOME=str(chome), CLOGEM_FAKE_ARGV_LOG=str(argv_log))
    proc = _run_top(proj, ["--god-mode"], "/build make a thing", _bin(tmp_path), env)
    assert proc.returncode == 0, _out(proc)
    assert all(TRUST_FLAGS_CODEX in c for c in _argv_of(_jsonl(argv_log), "codex"))
    assert not (chome / "state" / "trust.json").exists()


def test_restricted_folder_gets_no_trust_and_no_auto_approval_flags(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    calls, envs = _provider_calls(
        tmp_path, home, task="/ask hello there",
        CLOGEM_TRUST_WORKSPACE="1", CLOGEM_AUTO_PERMISSIONS="yes",
    )
    codex = _argv_of(calls, "codex")
    assert all(TRUST_FLAGS_CODEX not in c and not (AUTO_FLAGS_CODEX & set(c)) for c in codex), codex
    for c in calls:
        assert "--skip-trust" not in c and "--yolo" not in c, c
    assert "GEMINI_CLI_TRUST_WORKSPACE" not in envs.get("gemini", set())


# ---- MCP trust through the REPL (#91) ----
def test_mcp_plugins_lists_trust_state_and_trust_needs_a_terminal(tmp_path):
    import json as _j

    proj = tmp_path / "plain"
    proj.mkdir()
    cfg = _j.dumps({"jira": {"cmd": "npx", "args": "-y jira-mcp"}})
    proc = _run_cli(
        PKG, "/mcp/plugins\n/mcp/trust jira\n/mcp/tools jira\n/exit\n", _bin(tmp_path), cwd=proj,
        extra_env=_env(tmp_path, CLOGEM_MCP_PLUGINS_JSON=cfg),
    )
    out = _out(proc)
    assert "jira [NOT trusted]" in out
    assert "npx -y jira-mcp" in out
    assert "pin a version" in out
    assert "needs a terminal" in out
    assert "is not trusted" in out


def test_every_subprocess_that_can_run_project_code_gets_an_explicit_env():
    """ctags and docker are started with the scrubbed environment (#84)."""
    import re
    from pathlib import Path

    sym = (Path(PKG) / "clogem/context/symbols.py").read_text()
    assert "env=local_command_env()" in sym
    cli = (Path(PKG) / "clogem/cli.py").read_text()
    assert re.search(r'\["docker", "version"\][^)]*env=local_command_env\(\)', cli, re.S)
