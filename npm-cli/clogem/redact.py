from __future__ import annotations

import re
from typing import Optional

_TOKEN = r"[A-Za-z0-9_\-]"

# Order matters: specific formats first, generic assignments last.
_PATTERNS = [
    (
        "private-key",
        re.compile(
            r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.{0,8000}?-----END [A-Z ]{0,30}PRIVATE KEY-----",
            re.S,
        ),
    ),
    ("anthropic", re.compile(rf"\bsk-ant-{_TOKEN}{{16,}}")),
    ("openai", re.compile(rf"\bsk-(?:proj-)?{_TOKEN}{{20,}}")),
    ("google", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")),
    ("github", re.compile(r"\b(?:gh[pos]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("xai", re.compile(rf"\bxai-{_TOKEN}{{20,}}")),
    ("aws", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
]

_AUTH_HEADER = re.compile(r"(?im)^(\s*authorization\s*:)[ \t]*[^\r\n]+")
_BEARER = re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/\-]+=*")
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Za-z0-9_\-]{0,40}(?:api[_-]?key|token|secret|passwd|password)[\"']?)(\s*[:=]\s*)"
    r"(\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s\"',;]+)"
)
_ASSIGNMENT_HINT = re.compile(r"(?i)api[_-]?key|token|secret|passwd|password")

_CHUNK_THRESHOLD = 200_000
_CHUNK_SIZE = 50_000


def _chunks(text: str):
    """Yield pieces of at most _CHUNK_SIZE chars, split after a newline/space when possible."""
    pos, n = 0, len(text)
    while pos < n:
        end = min(pos + _CHUNK_SIZE, n)
        if end < n:
            cut = max(text.rfind("\n", pos, end), text.rfind(" ", pos, end))
            if cut > pos:
                end = cut + 1
        yield text[pos:end]
        pos = end


def redact_text(text: Optional[str]) -> str:
    """Mask secrets in *text*.

    Every pattern is bounded so the cost is linear in the input. Inputs longer
    than 200,000 characters are redacted in chunks of at most 50,000 characters,
    split after a newline or space where possible, so normal keys are never cut;
    a secret that spans a chunk boundary and is longer than a few hundred
    characters (e.g. a huge PEM block) may be missed.
    """
    if not text:
        return ""
    out = str(text)
    if len(out) > _CHUNK_THRESHOLD:
        return "".join(_redact_chunk(c) for c in _chunks(out))
    return _redact_chunk(out)


def _redact_chunk(out: str) -> str:
    for kind, pattern in _PATTERNS:
        out = pattern.sub(f"[REDACTED:{kind}]", out)
    out = _AUTH_HEADER.sub(lambda m: f"{m.group(1)} [REDACTED:authorization]", out)
    out = _BEARER.sub(lambda m: f"{m.group(1)} [REDACTED:bearer]", out)

    def _assign(m: "re.Match[str]") -> str:
        if m.group(3).startswith("[REDACTED:"):
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}[REDACTED:secret]"

    if not _ASSIGNMENT_HINT.search(out):
        return out
    return _ASSIGNMENT.sub(_assign, out)
