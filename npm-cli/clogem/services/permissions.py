"""Whether Codex and Gemini may auto-approve their tool calls, and whether local commands may run.

The answer is asked once, on the first /build, and remembered in the user's config file. A
remembered "yes" for Codex and Gemini is only used in folders the user has trusted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

_YES = {"1", "y", "yes", "true", "on"}
_NO = {"0", "n", "no", "false", "off"}


def normalize(value: Optional[str]) -> str:
    """``yes``, ``no``, ``ask`` or "" (not answered)."""
    v = (value or "").strip().lower()
    if v in _YES:
        return "yes"
    if v in _NO:
        return "no"
    return "ask" if v == "ask" else ""


@dataclass
class Decision:
    granted: bool
    source: str  # god-mode | env | saved | asked | denied
    note: str = ""


def decide(
    *,
    god_mode: bool,
    env_value: Optional[bool],
    saved: str,
    trusted: bool,
    require_trust: bool,
    interactive: bool,
    ask: Callable[[], Tuple[bool, bool]],
    save: Callable[[str], None],
    denied_note: str = "Set CLOGEM_AUTO_PERMISSIONS=yes if builds hang or fail.",
) -> Decision:
    """Settle one permission. ``ask`` returns ``(granted, remember)`` and is only called in a terminal."""
    if god_mode:
        return Decision(True, "god-mode")
    if env_value is not None:
        return Decision(env_value, "env")
    saved = normalize(saved)
    untrusted_note = ""
    if saved == "no":
        return Decision(False, "saved")
    if saved == "yes":
        if trusted or not require_trust:
            return Decision(True, "saved")
        untrusted_note = "A saved yes is not used here because this folder is not trusted."
    if not interactive:
        return Decision(False, "denied", (untrusted_note + " " + denied_note).strip())
    granted, remember = ask()
    if remember and saved == "":
        save("yes" if granted else "no")
    return Decision(granted, "asked", untrusted_note)
