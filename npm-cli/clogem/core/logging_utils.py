from __future__ import annotations

import logging
import os
import sys

from clogem.core.redact import RedactingFilter

_CONFIGURED = False


def debug_enabled() -> bool:
    # Support both prefixes for compatibility with historical docs/issues.
    val = (os.environ.get("CLOGEM_DEBUG") or os.environ.get("COGEM_DEBUG") or "").strip().lower()
    return val in ("1", "true", "yes", "on", "debug")


def get_logger(name: str) -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        level = logging.DEBUG if debug_enabled() else logging.WARNING
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        _install_redaction()
        # google-genai warns on every generate_content call about automatic
        # function calling. That warning is library advice, not a Clogem error.
        logging.getLogger("google.genai").setLevel(logging.ERROR)
        logging.getLogger("google_genai").setLevel(logging.ERROR)
        _CONFIGURED = True
    return logging.getLogger(name)


# Libraries that log request headers or bodies once they run at INFO or DEBUG.
_HTTP_LOGGERS = (
    "httpx", "httpcore", "openai", "urllib3", "requests", "aiohttp",
    "google_genai", "google.genai", "google.auth", "grpc",
)


def _install_redaction() -> None:
    """Mask secrets in every record that reaches a root handler."""
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())


def apply_verbose_logging() -> None:
    """``--verbose``: INFO for Clogem, but never HTTP-level detail, and always redacted."""
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, force=True,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _install_redaction()
    for name in _HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
