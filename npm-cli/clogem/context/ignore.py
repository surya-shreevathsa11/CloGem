"""One shared scan policy for every workspace scanner.

``iter_workspace_files`` is the only way repo context, the vector index, the
symbol index (fingerprint and ctags file list) and ``@folder`` listings may
enumerate files.

Enumeration:

* Inside a git work tree: ``git ls-files -z --cached --others
  --exclude-standard`` run from ``root`` (git itself applies ``.gitignore``,
  nested ignores and global excludes, and limits output to the ``root``
  subtree). If git is missing or fails, the walk below is used.
* Otherwise: ``os.walk`` with directory pruning.

Always applied, whatever any ignore file says (an ignore file can only remove
files, never add them back):

* directories named in ``EXCLUDED_DIR_NAMES`` (``.git``, ``node_modules``, ...),
* ``is_sensitive_relpath`` paths (``.env``, ``id_rsa``, ``credentials.json``...),
* symlinked files and any file whose real path leaves ``root``,
* the extension filter, per-file size cap and ``max_files`` cap.

Then ``.clogemignore`` in ``root`` is applied, and, for non-git folders only,
the root ``.gitignore``. Both use the same documented SUBSET of gitignore:

* blank lines and lines starting with ``#`` are skipped;
* a trailing ``/`` matches directories only (and everything below them);
* a pattern with no ``/`` (besides a trailing one) matches a name at any depth;
* a leading ``/`` or a ``/`` in the middle anchors the pattern to ``root``;
* ``*`` and ``?`` match within one path segment; a ``**`` segment matches zero
  or more path segments;
* matching is case-sensitive;
* lines starting with ``!`` (negation) are NOT supported and are ignored;
* nested ``.clogemignore`` / ``.gitignore`` files are not read (git folders get
  nested ``.gitignore`` handling from git itself).

Results are absolute paths in sorted (relative path) order. Unreadable entries
are skipped; nothing here raises on filesystem errors.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from typing import Iterable, Iterator, List, Optional, Tuple

from clogem.context.sensitive_paths import (
    EXCLUDED_DIR_NAMES,
    is_safe_source_file,
    is_sensitive_relpath,
)

IGNORE_FILE_NAME = ".clogemignore"
_GITIGNORE_NAME = ".gitignore"
_MAX_IGNORE_FILE_BYTES = 256_000


def _segment_regex(seg: str) -> str:
    out = []
    for ch in seg:
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def _compile(line: str) -> Optional[Tuple[re.Pattern, bool, bool]]:
    """Return (regex, dir_only, any_depth) or None for lines to skip."""
    line = line.rstrip("\r\n")
    if not line.strip() or line.lstrip().startswith("#") or line.startswith("!"):
        return None
    pat = line.strip()
    dir_only = pat.endswith("/")
    pat = pat.rstrip("/")
    anchored = pat.startswith("/")
    pat = pat.lstrip("/")
    if not pat:
        return None
    any_depth = "/" not in pat and not anchored
    segs = [s for s in pat.split("/") if s]
    parts: List[str] = []
    for i, seg in enumerate(segs):
        last = i == len(segs) - 1
        if seg == "**":
            parts.append(r"(?:[^/]+/)*" if not last else r".*")
        else:
            parts.append(_segment_regex(seg) + ("" if last else "/"))
    regex = "".join(parts)
    if any_depth:
        regex = "(?:.*/)?" + regex
    return re.compile("^" + regex + "$"), dir_only, any_depth


class IgnoreRules:
    """Parsed ``.clogemignore`` (and optionally root ``.gitignore``) patterns."""

    def __init__(self, lines: Iterable[str] = ()) -> None:
        self._rules: List[Tuple[re.Pattern, bool]] = []
        for line in lines:
            c = _compile(line)
            if c:
                self._rules.append((c[0], c[1]))

    @classmethod
    def load(cls, root: str, *, use_gitignore: bool = False) -> "IgnoreRules":
        lines: List[str] = []
        names = [IGNORE_FILE_NAME] + ([_GITIGNORE_NAME] if use_gitignore else [])
        for name in names:
            try:
                with open(os.path.join(root, name), "rb") as f:
                    raw = f.read(_MAX_IGNORE_FILE_BYTES)
            except OSError:
                continue
            lines.extend(raw.decode("utf-8", errors="replace").splitlines())
        return cls(lines)

    def _match(self, rel: str, is_dir: bool) -> bool:
        for rx, dir_only in self._rules:
            if dir_only and not is_dir:
                continue
            if rx.match(rel):
                return True
        return False

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        """True when ``rel_path`` (relative to the root) or any parent dir matches."""
        rel = rel_path.replace("\\", "/").strip("/")
        if rel.startswith("./"):
            rel = rel[2:]
        if not rel or not self._rules:
            return False
        parts = rel.split("/")
        for i in range(1, len(parts)):
            if self._match("/".join(parts[:i]), True):
                return True
        return self._match(rel, is_dir)


_GIT_TIMEOUT = 30.0
_GIT_MAX_CANDIDATES = 500_000


def _git_candidates(root: str) -> Optional[List[str]]:
    """Relative paths (``/`` separated) from git, or None when git cannot be used.

    Output is read incrementally and reading stops after ``_GIT_MAX_CANDIDATES``
    entries (what was read is kept). A timeout or any error returns None so the
    caller falls back to the bounded walk.
    """
    try:
        proc = subprocess.Popen(
            ["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
    except Exception:
        return None
    rels: set = set()
    state = {"capped": False}

    def _read() -> None:
        buf = b""
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                buf += chunk
                parts = buf.split(b"\0")
                buf = parts.pop()
                for p in parts:
                    if p:
                        rels.add(p.decode("utf-8", "surrogateescape"))
                    if len(rels) >= _GIT_MAX_CANDIDATES:
                        state["capped"] = True
                        return
            if buf and len(rels) < _GIT_MAX_CANDIDATES:
                rels.add(buf.decode("utf-8", "surrogateescape"))
        except Exception:
            pass

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(_GIT_TIMEOUT)
    timed_out = t.is_alive()
    if timed_out or state["capped"]:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass
    if timed_out:
        # The reader thread may still hold the pipe (a child can outlive the kill);
        # do not close it here, the daemon thread ends when the pipe does.
        return None
    try:
        proc.stdout.close()
    except Exception:
        pass
    if not state["capped"] and proc.returncode != 0:
        return None
    return sorted(rels)


def _walk_candidates(root: str, exclude: Iterable[str], rules: IgnoreRules) -> List[str]:
    rels: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        kept = []
        for d in sorted(dirnames):
            if d in exclude:
                continue
            rel = f"{rel_dir}/{d}" if rel_dir else d
            if rules.is_ignored(rel, is_dir=True):
                continue
            kept.append(d)
        dirnames[:] = kept
        for fn in filenames:
            rels.append(f"{rel_dir}/{fn}" if rel_dir else fn)
        if len(rels) >= _GIT_MAX_CANDIDATES:
            break
    rels.sort()
    return rels


def iter_workspace_files(
    root: str,
    *,
    include_exts: Optional[Iterable[str]] = None,
    exclude_dir_names: Iterable[str] = EXCLUDED_DIR_NAMES,
    max_bytes_per_file: Optional[int] = None,
    max_files: Optional[int] = None,
) -> Iterator[str]:
    """Yield absolute paths of regular files in ``root`` under the shared scan policy."""
    root = os.path.abspath(root)
    exclude = frozenset(exclude_dir_names)
    exts = {e.lower() for e in include_exts} if include_exts is not None else None

    candidates = _git_candidates(root)
    is_git = candidates is not None
    rules = IgnoreRules.load(root, use_gitignore=not is_git)
    if candidates is None:
        candidates = _walk_candidates(root, exclude, rules)

    count = 0
    for rel in candidates:
        if max_files is not None and count >= max_files:
            return
        parts = rel.split("/")
        if any(p in exclude for p in parts[:-1]):
            continue
        if is_sensitive_relpath(rel):
            continue
        if exts is not None and os.path.splitext(parts[-1])[1].lower() not in exts:
            continue
        fp = os.path.join(root, *parts)
        if not os.path.isfile(fp) or not is_safe_source_file(fp, root):
            continue
        if rules.is_ignored(rel):
            continue
        if max_bytes_per_file is not None:
            try:
                if os.path.getsize(fp) > max_bytes_per_file:
                    continue
            except OSError:
                continue
        count += 1
        yield fp
