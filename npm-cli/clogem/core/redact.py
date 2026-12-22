from __future__ import annotations

import json
import logging
import re
from typing import Any, Mapping, Optional, Tuple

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


def redact_with_count(text: Optional[str]) -> Tuple[str, int]:
    """Like ``redact_text`` but also returns how many secrets were masked."""
    if not text:
        return "", 0
    out = str(text)
    pieces = list(_chunks(out)) if len(out) > _CHUNK_THRESHOLD else [out]
    total = 0
    done = []
    for piece in pieces:
        red, n = _redact_chunk_counted(piece)
        done.append(red)
        total += n
    return "".join(done), total


def redact_text(text: Optional[str]) -> str:
    """Mask secrets in *text*.

    Every pattern is bounded so the cost is linear in the input. Inputs longer
    than 200,000 characters are redacted in chunks of at most 50,000 characters,
    split after a newline or space where possible, so normal keys are never cut;
    a secret that spans a chunk boundary and is longer than a few hundred
    characters (e.g. a huge PEM block) may be missed.
    """
    return redact_with_count(text)[0]


def contains_secret(text: Optional[str]) -> bool:
    return redact_with_count(text)[1] > 0


def _redact_chunk(out: str) -> str:
    return _redact_chunk_counted(out)[0]


def _redact_chunk_counted(out: str) -> Tuple[str, int]:
    count = 0
    for kind, pattern in _PATTERNS:
        out, n = pattern.subn(f"[REDACTED:{kind}]", out)
        count += n
    out, n = _AUTH_HEADER.subn(lambda m: f"{m.group(1)} [REDACTED:authorization]", out)
    count += n
    out, n = _BEARER.subn(lambda m: f"{m.group(1)} [REDACTED:bearer]", out)
    count += n

    fresh = [0]

    def _assign(m: "re.Match[str]") -> str:
        if m.group(3).startswith("[REDACTED:"):
            return m.group(0)
        fresh[0] += 1
        return f"{m.group(1)}{m.group(2)}[REDACTED:secret]"

    if not _ASSIGNMENT_HINT.search(out):
        return out, count
    out = _ASSIGNMENT.sub(_assign, out)
    return out, count + fresh[0]


_PREFIX = re.compile(r"^[A-Za-z]{1,6}-")


def mask_secret(value: Optional[str]) -> str:
    """A display form that identifies a key without revealing it: ``sk-...abcd``."""
    v = (value or "").strip()
    if not v:
        return "(unset)"
    if len(v) < 12:
        return "****"
    m = _PREFIX.match(v)
    return f"{m.group(0) if m else ''}...{v[-4:]}"


_SECRET_FIELD = re.compile(r"(?i)api[_-]?key|token|secret|passw(?:or)?d|credential|private[_-]?key")


def _mask_mcp_json(raw: str) -> str:
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return "****"

    def walk(node: Any, in_env: bool = False) -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if in_env and isinstance(v, (str, int, float)):
                    out[k] = mask_secret(str(v)) if _SECRET_FIELD.search(str(k)) else redact_text(str(v))
                else:
                    out[k] = walk(v, in_env=(str(k) == "env"))
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]
        if isinstance(node, str):
            return redact_text(node)
        return node

    return json.dumps(walk(data), ensure_ascii=False)


def safe_settings_dict(settings: Any) -> dict:
    """Settings (or a mapping) in a form that is safe to print, log or paste into a bug report."""
    if hasattr(settings, "as_dict"):
        data = settings.as_dict()
    else:
        data = dict(settings)
    out: dict = {}
    for key, value in data.items():
        if key == "mcp_plugins_json":
            out[key] = _mask_mcp_json(str(value or ""))
        elif isinstance(value, str) and value and _SECRET_FIELD.search(str(key)):
            out[key] = mask_secret(value)
        elif isinstance(value, str):
            out[key] = redact_text(value)
        else:
            out[key] = value
    return out


class RedactingFilter(logging.Filter):
    """Logging filter that masks secrets in the final message of every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - never let a bad format string break logging
            return True
        clean = redact_text(message)
        if clean != message:
            record.msg = clean
            record.args = ()
        return True
