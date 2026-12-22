from __future__ import annotations

import re
from typing import Optional

_TOKEN = r"[A-Za-z0-9_\-]"

# Order matters: specific formats first, generic assignments last.
_PATTERNS = [
    (
        "private-key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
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
    r"(?i)\b([A-Za-z0-9_\-]*(?:api[_-]?key|token|secret|passwd|password)[\"']?)(\s*[:=]\s*)"
    r"(\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s\"',;]+)"
)


def redact_text(text: Optional[str]) -> str:
    if not text:
        return ""
    out = str(text)
    for kind, pattern in _PATTERNS:
        out = pattern.sub(f"[REDACTED:{kind}]", out)
    out = _AUTH_HEADER.sub(lambda m: f"{m.group(1)} [REDACTED:authorization]", out)
    out = _BEARER.sub(lambda m: f"{m.group(1)} [REDACTED:bearer]", out)

    def _assign(m: "re.Match[str]") -> str:
        if m.group(3).startswith("[REDACTED:"):
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}[REDACTED:secret]"

    return _ASSIGNMENT.sub(_assign, out)
