"""A one-time explanation of what Clogem sends to which service."""

from __future__ import annotations

import os

_MARKER = "privacy-notice-shown"

DISCLOSURE_TEXT = (
    "What Clogem sends, and where\n"
    "  - Your prompt, files you @-mention, repository context for /build and your saved memory notes go to "
    "the providers you use: Codex (OpenAI), Gemini (Google), Grok (xAI) and Claude (Anthropic) for the roles "
    "you gave them. Nothing else leaves your machine.\n"
    "  - Files that look like secrets (.env, keys, credentials) are never read. Key-shaped text inside other "
    "files is redacted before sending, and Clogem tells you how many were redacted.\n"
    "  - Add a .clogemignore file to keep other paths out. Run /config to see settings with secrets masked.\n"
)


def should_show(state_dir: str) -> bool:
    return not os.path.exists(os.path.join(state_dir, _MARKER))


def mark_shown(state_dir: str) -> None:
    try:
        os.makedirs(state_dir, mode=0o700, exist_ok=True)
        with open(os.path.join(state_dir, _MARKER), "w", encoding="utf-8") as f:
            f.write("1\n")
    except OSError:
        pass
