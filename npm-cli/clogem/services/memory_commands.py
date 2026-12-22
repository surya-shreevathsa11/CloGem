"""``/memory``: show, forget and clear what Clogem remembers."""

from __future__ import annotations

from typing import Any, Callable

from clogem.state.memory import MemoryStore, clear_memory, forget_entry, list_entries

_USAGE = "Usage: /memory [show] | /memory forget <n> | /memory forget global <n> | /memory clear"


def handle_memory_command(
    task: str,
    *,
    project_store: MemoryStore,
    global_store: MemoryStore,
    console: Any,
    Text: Callable[..., Any],
    MUTED: str,
    LOG_WARN: str,
    LOG_OK: str,
    confirm: Callable[[str], bool],
) -> bool:
    """Handle a /memory command. Returns False when ``task`` is not one."""
    parts = task.strip().split()
    if not parts or parts[0].lower() != "/memory":
        return False
    sub = parts[1].lower() if len(parts) > 1 else "show"

    def say(msg: str, style: str = MUTED) -> None:
        console.print(Text(msg, style=style))

    if sub == "show" and len(parts) <= 2:
        project = list_entries(_load(project_store))
        shared = list_entries(_load(global_store, create=False))
        if not project and not shared:
            say("Clogem has nothing remembered yet.")
            return True
        console.print()
        for title, rows in (("This project", project), ("Everywhere", shared)):
            if not rows:
                continue
            say(title, "bold")
            for n, (label, text, _i) in enumerate(rows, 1):
                say(f"  {n}. [{label}] {text}")
            console.print()
        say("Forget one with /memory forget <n> (add 'global' for the Everywhere list), or /memory clear.")
        return True

    if sub == "forget":
        rest = parts[2:]
        store = project_store
        if rest and rest[0].lower() == "global":
            store, rest = global_store, rest[1:]
        if len(rest) != 1 or not rest[0].isdigit():
            say(_USAGE, LOG_WARN)
            return True
        result: dict = {}

        def _do(mem: dict) -> None:
            result["ok"], result["what"] = forget_entry(mem, int(rest[0]))

        store.update(_do)
        if result["ok"]:
            say(f"Forgot: {result['what']}", LOG_OK)
        else:
            say(result["what"], LOG_WARN)
        return True

    if sub == "clear" and len(parts) == 2:
        if not confirm("Forget everything Clogem remembers for this project?"):
            say("Nothing was cleared.")
            return True
        project_store.update(clear_memory)
        say("Cleared this project's memory. Memory shared across projects was not touched.", LOG_OK)
        return True

    say(_USAGE, LOG_WARN)
    return True


def _load(store: MemoryStore, create: bool = True) -> dict:
    import os

    if not create and not os.path.isfile(store.path):
        return {}
    return store.load()
