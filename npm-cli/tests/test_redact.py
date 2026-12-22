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
