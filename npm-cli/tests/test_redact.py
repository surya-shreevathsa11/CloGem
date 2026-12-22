from __future__ import annotations

import pytest

from clogem.core.redact import redact_text

PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEabc123\nxyz789\n-----END RSA PRIVATE KEY-----"
)

SECRETS = [
    ("sk-abcdefghijklmnopqrstuvwxyz123456", "openai"),
    ("sk-proj-abcdefghijklmnopqrstuvwxyz_123-456", "openai"),
    ("sk-ant-api03-abcdefghijklmnopqrstuvwxyz123456", "anthropic"),
    ("AIzaSyA1234567890abcdefghijklmnopqrstuv", "google"),
    ("ghp_abcdefghijklmnopqrstuvwxyz0123456789", "github"),
    ("gho_abcdefghijklmnopqrstuvwxyz0123456789", "github"),
    ("ghs_abcdefghijklmnopqrstuvwxyz0123456789", "github"),
    ("github_pat_11ABCDEFG0abcdefghijklmnop_qrstuvwxyz", "github"),
    ("xai-abcdefghijklmnopqrstuvwxyz0123456789", "xai"),
    ("AKIAABCDEFGHIJKLMNOP", "aws"),
]


@pytest.mark.parametrize("secret,kind", SECRETS)
def test_token_formats(secret: str, kind: str):
    out = redact_text(f"use {secret} for it")
    assert secret not in out
    assert f"[REDACTED:{kind}]" in out
    assert out.startswith("use ") and out.endswith(" for it")


def test_bearer_token():
    out = redact_text("curl -H 'x' Bearer abc.DEF-123_xyz== done")
    assert "abc.DEF-123_xyz" not in out
    assert "[REDACTED:bearer]" in out


def test_authorization_header_line():
    out = redact_text("GET / HTTP/1.1\nAuthorization: Basic dXNlcjpwYXNz\nHost: x")
    assert "dXNlcjpwYXNz" not in out
    assert "[REDACTED:authorization]" in out
    assert "Host: x" in out


def test_pem_block():
    out = redact_text(f"before\n{PEM}\nafter")
    assert "MIIEabc123" not in out
    assert "[REDACTED:private-key]" in out
    assert "before" in out and "after" in out


@pytest.mark.parametrize(
    "text,name,value",
    [
        ("API_KEY=supersecret123", "API_KEY", "supersecret123"),
        ("export SECRET=hunter2hunter2", "SECRET", "hunter2hunter2"),
        ("PASSWORD=p@ssw0rd!", "PASSWORD", "p@ssw0rd!"),
        ("token: abcd1234efgh", "token", "abcd1234efgh"),
        ('OPENAI_API_KEY="quoted-value-1"', "OPENAI_API_KEY", "quoted-value-1"),
        ('{"api_key": "abc123xyz"}', '"api_key"', "abc123xyz"),
        ("{'API_KEY': 'v-secret-1'}", "'API_KEY'", "v-secret-1"),
        ('{"access_token": "tok-value-9"}', '"access_token"', "tok-value-9"),
        ('"password": "hunter2hunter2"', '"password"', "hunter2hunter2"),
    ],
)
def test_generic_assignments_keep_name(text: str, name: str, value: str):
    out = redact_text(text)
    assert value not in out
    assert name in out
    assert "[REDACTED:secret]" in out


@pytest.mark.parametrize(
    "text",
    [
        "build a todo app with a login form",
        "edit clogem/services/plan_pipeline.py and tests/test_paths.py",
        "set max_tokens=4096 and temperature=0.2",
        "the sk- prefix is used by some vendors",
        "/home/user/.config/clogem/config.toml",
        "tokenizer: fast",
        '{"max_tokens": 4096}',
        '"max_tokens": 4096',
    ],
)
def test_non_secrets_unchanged(text: str):
    assert redact_text(text) == text


def test_empty_and_none():
    assert redact_text(None) == ""
    assert redact_text("") == ""


@pytest.mark.parametrize(
    "chunk",
    ["a-", "ab_cd-", "x", "api_key ", "-----BEGIN PRIVATE KEY----- ", "Bearer ", "token="],
)
def test_redaction_is_linear_on_huge_input(chunk: str):
    import time

    text = chunk * (300000 // len(chunk))
    start = time.perf_counter()
    redact_text(text)
    # Generous bound for slow CI; a quadratic regression takes minutes on these inputs.
    assert time.perf_counter() - start < 10.0


def test_real_key_redacted_inside_huge_text():
    key = "sk-ant-" + "A1b2C3d4" * 4
    filler = "a-" * 150000
    out = redact_text(f"{filler}\nkey is {key} ok\n{filler}")
    assert key not in out
    assert "[REDACTED:anthropic]" in out


def test_real_key_redacted_in_first_and_last_chunk_of_huge_text():
    key = "sk-ant-" + "A1b2C3d4" * 4
    body = "word " * 100000
    out = redact_text(f"{key} {body} {key}")
    assert key not in out


# ---- shared helpers used by prompts, /config, logs and errors (#86, #94) ----
from clogem.core.redact import (
    RedactingFilter,
    contains_secret,
    mask_secret,
    redact_with_count,
    safe_settings_dict,
)


def test_redact_with_count_counts_every_match():
    a = "sk-ant-" + "A1b2C3d4" * 4
    b = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    out, n = redact_with_count(f"one {a} two {b} three password=hunter2")
    assert n == 3
    assert a not in out and b not in out and "hunter2" not in out
    assert redact_with_count("nothing here") == ("nothing here", 0)
    assert redact_with_count("") == ("", 0)


def test_contains_secret():
    assert contains_secret("key sk-abcdefghijklmnopqrstuvwxyz123456")
    assert contains_secret("API_KEY=abc12345")
    assert not contains_secret("use the openai client")


def test_mask_secret_keeps_only_a_hint():
    assert mask_secret("sk-abcdefghijklmnopqrstuvwxyz1234") == "sk-...1234"
    assert mask_secret("shortkey") == "****"
    assert mask_secret("") == "(unset)"
    assert mask_secret(None) == "(unset)"


def test_safe_settings_dict_masks_mcp_json_values_and_keeps_structure():
    import json

    from clogem.core.config import Settings

    raw = json.dumps({"jira": {"cmd": "jira-mcp", "env": {"JIRA_TOKEN": "tok-123456789", "URL": "https://x"}, "env_pass": ["A"]}})
    s = Settings(mcp_plugins_json=raw)
    out = safe_settings_dict(s)
    blob = json.dumps(out)
    assert "tok-123456789" not in blob
    assert "jira-mcp" in blob and "JIRA_TOKEN" in blob
    assert out["mcp_plugins_json"]  # still shown, but masked
    assert safe_settings_dict(Settings())["mcp_plugins_json"] == ""


def test_safe_settings_dict_masks_any_secret_looking_field():
    out = safe_settings_dict({"openai_api_key": "sk-abcdefghijklmnopqrstuvwxyz1234", "model": "gpt", "note": "sk-abcdefghijklmnopqrstuvwxyz1234"})
    assert out["openai_api_key"] == "sk-...1234"
    assert out["model"] == "gpt"
    assert "abcdefghijklmnop" not in out["note"]


def test_logging_filter_redacts_message_and_args():
    import logging

    rec = logging.LogRecord("x", logging.INFO, "f", 1, "auth failed for %s", ("sk-abcdefghijklmnopqrstuvwxyz123456",), None)
    assert RedactingFilter().filter(rec) is True
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in rec.getMessage()
    rec2 = logging.LogRecord("x", logging.INFO, "f", 1, "Authorization: Bearer abc.def.ghi", (), None)
    RedactingFilter().filter(rec2)
    assert "abc.def.ghi" not in rec2.getMessage()
