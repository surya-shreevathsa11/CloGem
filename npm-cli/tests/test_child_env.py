from __future__ import annotations

import os
import subprocess
import sys

import pytest

from clogem.safety.child_env import (
    PROVIDER_KEYS,
    is_secret_env_name,
    local_command_env,
    mcp_plugin_env,
    provider_env,
    scrubbed_env,
)

ALL_KEYS = {
    "OPENAI_API_KEY": "sk-openai-secret",
    "GEMINI_API_KEY": "gem-secret",
    "ANTHROPIC_API_KEY": "sk-ant-secret",
    "XAI_API_KEY": "xai-secret",
}
BASE = {"PATH": "/usr/bin", "HOME": "/home/u", "LANG": "C.UTF-8", "NVM_DIR": "/home/u/.nvm", **ALL_KEYS}


@pytest.mark.parametrize(
    "name",
    [
        "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY",
        "GH_TOKEN", "GITHUB_TOKEN", "NPM_TOKEN", "PYPI_TOKEN", "MY_SERVICE_SECRET", "DB_PASSWORD",
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AZURE_CLIENT_SECRET",
        "SSH_AUTH_SOCK", "SOME_PRIVATE_KEY", "STRIPE_API_KEY", "slack_token", "Github_Token",
        "GOOGLE_APPLICATION_CREDENTIALS",
    ],
)
def test_secret_names_are_detected(name):
    assert is_secret_env_name(name)


@pytest.mark.parametrize(
    "name",
    ["PATH", "HOME", "LANG", "NVM_DIR", "VIRTUAL_ENV", "PYTHONPATH", "CI", "TERM", "SHELL",
     "MAX_TOKENS", "TOKENIZERS_PARALLELISM", "KEYBOARD", "CLOGEM_HOME", "CLOGEM_WORKSPACE",
     "GOOGLE_CLOUD_PROJECT", "NODE_ENV"],
)
def test_ordinary_names_are_kept(name):
    assert not is_secret_env_name(name)


def test_scrubbed_env_removes_every_secret_and_keeps_the_rest():
    env = scrubbed_env(BASE)
    assert not (set(ALL_KEYS) & set(env))
    assert env["PATH"] == "/usr/bin" and env["NVM_DIR"] == "/home/u/.nvm" and env["LANG"] == "C.UTF-8"


def test_scrubbed_env_does_not_mutate_its_input():
    base = dict(BASE)
    scrubbed_env(base)
    assert base == BASE


def test_pass_env_opt_in_keeps_named_variables():
    env = scrubbed_env({**BASE, "CLOGEM_PASS_ENV": "GH_TOKEN, NPM_TOKEN", "GH_TOKEN": "g", "NPM_TOKEN": "n"})
    assert env["GH_TOKEN"] == "g" and env["NPM_TOKEN"] == "n"
    assert "OPENAI_API_KEY" not in env


def test_pass_env_cannot_pass_the_pass_list_itself_or_empty_names():
    env = scrubbed_env({**BASE, "CLOGEM_PASS_ENV": " , ,OPENAI_API_KEY"})
    assert env["OPENAI_API_KEY"] == "sk-openai-secret"


@pytest.mark.parametrize(
    "provider,own",
    [
        ("codex", {"OPENAI_API_KEY"}),
        ("gemini", {"GEMINI_API_KEY"}),
        ("grok", {"XAI_API_KEY"}),
        ("claude", {"ANTHROPIC_API_KEY"}),
    ],
)
def test_provider_env_keeps_only_that_providers_credentials(provider, own):
    env = provider_env(provider, BASE)
    present = set(ALL_KEYS) & set(env)
    assert present == own
    assert env["PATH"] == "/usr/bin"


def test_provider_env_keeps_google_credentials_for_gemini_only():
    base = {**BASE, "GOOGLE_API_KEY": "g", "GOOGLE_APPLICATION_CREDENTIALS": "/x.json", "GITHUB_TOKEN": "t"}
    assert {"GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS"} <= set(provider_env("gemini", base))
    assert not ({"GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS"} & set(provider_env("codex", base)))
    assert "GITHUB_TOKEN" not in provider_env("gemini", base)


def test_provider_env_unknown_provider_gets_nothing_secret():
    env = provider_env("unknown", BASE)
    assert not (set(ALL_KEYS) & set(env))


def test_local_command_env_is_fully_scrubbed():
    env = local_command_env(BASE)
    assert not (set(ALL_KEYS) & set(env))


def test_mcp_plugin_env_has_only_declared_secrets():
    base = {**BASE, "JIRA_API_TOKEN": "jira", "SENTRY_AUTH_TOKEN": "sentry"}
    env = mcp_plugin_env({"JIRA_BASE_URL": "https://x"}, ["JIRA_API_TOKEN"], base)
    assert env["JIRA_API_TOKEN"] == "jira"
    assert env["JIRA_BASE_URL"] == "https://x"
    assert "SENTRY_AUTH_TOKEN" not in env
    assert not (set(ALL_KEYS) & set(env))


def test_mcp_plugin_env_explicit_values_win_over_inherited():
    env = mcp_plugin_env({"OPENAI_API_KEY": "explicit"}, [], BASE)
    assert env["OPENAI_API_KEY"] == "explicit"


def test_provider_keys_table_covers_the_four_providers():
    assert set(PROVIDER_KEYS) >= {"codex", "gemini", "grok", "claude"}


def test_a_real_child_process_sees_no_secret(monkeypatch):
    for k, v in ALL_KEYS.items():
        monkeypatch.setenv(k, v)
    code = "import os, json; print(json.dumps(sorted(k for k in os.environ if k.endswith('_API_KEY'))))"
    out = subprocess.run(
        [sys.executable, "-c", code], env=local_command_env(), capture_output=True, text=True
    ).stdout
    assert out.strip() == "[]"
    out2 = subprocess.run(
        [sys.executable, "-c", code], env=provider_env("codex"), capture_output=True, text=True
    ).stdout
    assert out2.strip() == '["OPENAI_API_KEY"]'
    assert os.environ["OPENAI_API_KEY"] == "sk-openai-secret"
