from __future__ import annotations

import os
import re
import secrets
import stat
import tempfile
from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from clogem.safety.protected_paths import normalize_model_path, protected_reason


@dataclass(frozen=True)
class WritePlanItem:
    original_name: str
    target_path: str
    allowed: bool
    reason: str = ""


@dataclass(frozen=True)
class UnifiedDiffHunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[str]


@dataclass(frozen=True)
class UnifiedDiffFilePatch:
    old_path: str
    new_path: str
    hunks: List[UnifiedDiffHunk]


def is_within_root(root: str, path: str) -> bool:
    try:
        r = os.path.realpath(root)
        p = os.path.realpath(path)
    except OSError:
        return False
    return p == r or p.startswith(r + os.sep)


def plan_safe_writes(
    *,
    repo_root: str,
    file_map: Dict[str, str],
) -> List[WritePlanItem]:
    """
    Build a safe write plan for model-generated FILE: outputs.

    Rules:
    - normalize file path relative to repo_root
    - deny empty names and names ending with separator
    - deny writes outside repo_root (path traversal, absolute out-root)
    """
    repo_root = os.path.realpath(repo_root)
    out: List[WritePlanItem] = []
    for raw_name in file_map.keys():
        name = (raw_name or "").strip()
        if not name:
            out.append(
                WritePlanItem(
                    original_name=raw_name,
                    target_path="",
                    allowed=False,
                    reason="empty file name",
                )
            )
            continue

        normalized = name.replace("\\", os.sep).replace("/", os.sep)
        if normalized.endswith(os.sep):
            out.append(
                WritePlanItem(
                    original_name=raw_name,
                    target_path="",
                    allowed=False,
                    reason="directory path not allowed",
                )
            )
            continue

        # Always resolve relative to repo root unless already absolute.
        if os.path.isabs(normalized):
            candidate = normalized
        else:
            candidate = os.path.join(repo_root, normalized)

        try:
            parent = os.path.dirname(candidate) or repo_root
            parent_real = os.path.realpath(parent)
            final = os.path.realpath(candidate)
        except OSError:
            out.append(
                WritePlanItem(
                    original_name=raw_name,
                    target_path="",
                    allowed=False,
                    reason="path resolution failed",
                )
            )
            continue

        if not is_within_root(repo_root, parent_real):
            out.append(
                WritePlanItem(
                    original_name=raw_name,
                    target_path=final,
                    allowed=False,
                    reason="parent escapes repo root",
                )
            )
            continue

        if not is_within_root(repo_root, final):
            out.append(
                WritePlanItem(
                    original_name=raw_name,
                    target_path=final,
                    allowed=False,
                    reason="target escapes repo root",
                )
            )
            continue

        out.append(
            WritePlanItem(
                original_name=raw_name,
                target_path=final,
                allowed=True,
                reason="",
            )
        )
    return out


_HUNK_RE = re.compile(r"^@@\s*-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s*@@")


def parse_unified_diff(diff_text: str) -> List[UnifiedDiffFilePatch]:
    lines = (diff_text or "").splitlines()
    patches: List[UnifiedDiffFilePatch] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith("--- "):
            i += 1
            continue
        old_path = line[4:].strip()
        i += 1
        if i >= len(lines) or not lines[i].startswith("+++ "):
            continue
        new_path = lines[i][4:].strip()
        i += 1
        hunks: List[UnifiedDiffHunk] = []
        while i < len(lines):
            cur = lines[i]
            if cur.startswith("--- "):
                break
            m = _HUNK_RE.match(cur)
            if not m:
                i += 1
                continue
            old_start = int(m.group(1))
            old_count = int(m.group(2) or "1")
            new_start = int(m.group(3))
            new_count = int(m.group(4) or "1")
            i += 1
            hunk_lines: List[str] = []
            while i < len(lines):
                l2 = lines[i]
                if l2.startswith("@@") or l2.startswith("--- "):
                    break
                if l2.startswith("\\ No newline"):
                    i += 1
                    continue
                if l2[:1] in (" ", "+", "-"):
                    hunk_lines.append(l2)
                i += 1
            hunks.append(
                UnifiedDiffHunk(
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    lines=hunk_lines,
                )
            )
        patches.append(
            UnifiedDiffFilePatch(old_path=old_path, new_path=new_path, hunks=hunks)
        )
    return patches


def _normalize_diff_path(path: str) -> str:
    p = (path or "").strip()
    if p.startswith("a/") or p.startswith("b/"):
        return p[2:]
    return p


def apply_hunks_to_lines(
    orig: List[str], hunks: Sequence[UnifiedDiffHunk], name: str
) -> Tuple[Optional[str], Optional[str]]:
    """Apply hunks to ``orig`` (lines) in memory. Returns (new_text, error)."""
    out: List[str] = []
    idx = 0
    for h in hunks:
        start = max(0, h.old_start - 1)
        if start < idx:
            start = idx
        if start > len(orig):
            return None, f"Hunk start out of bounds in {name}"
        out.extend(orig[idx:start])
        idx = start
        for hl in h.lines:
            tag = hl[:1]
            txt = hl[1:]
            if tag == " ":
                if idx >= len(orig) or orig[idx] != txt:
                    return None, f"Context mismatch in {name} near line {idx + 1}"
                out.append(orig[idx])
                idx += 1
            elif tag == "-":
                if idx >= len(orig) or orig[idx] != txt:
                    return None, f"Delete mismatch in {name} near line {idx + 1}"
                idx += 1
            elif tag == "+":
                out.append(txt)
    out.extend(orig[idx:])
    return "\n".join(out) + ("\n" if out else ""), None


def apply_unified_diff_safely(
    *,
    repo_root: str,
    diff_text: str,
) -> Tuple[Dict[str, str], List[str]]:
    """
    Apply unified diff patches to existing files under repo_root.
    Returns (written_map, errors). written_map keys are normalized repo-relative paths.
    """
    repo_root = os.path.realpath(repo_root)
    written: Dict[str, str] = {}
    errors: List[str] = []

    patches = parse_unified_diff(diff_text)
    if not patches:
        return {}, ["No unified diff file patches were detected."]

    # Validate targets first.
    target_map: Dict[str, str] = {}
    for p in patches:
        np = _normalize_diff_path(p.new_path)
        op = _normalize_diff_path(p.old_path)
        if np in ("/dev/null", "NUL"):
            errors.append(f"Patch for '{op}' attempts deletion/new-file mode; use FILE: for new files.")
            continue
        target_map[np] = ""
    plan = plan_safe_writes(repo_root=repo_root, file_map=target_map)
    blocked = {x.original_name: x.reason for x in plan if not x.allowed}

    for p in patches:
        np = _normalize_diff_path(p.new_path)
        op = _normalize_diff_path(p.old_path)
        if np in blocked:
            errors.append(f"Blocked patch '{np}': {blocked[np]}")
            continue
        abs_target = os.path.realpath(os.path.join(repo_root, np))
        if not os.path.isfile(abs_target):
            errors.append(f"Patch target does not exist: {np} (use FILE: for new files)")
            continue
        try:
            with open(abs_target, "r", encoding="utf-8", errors="replace") as f:
                orig = f.read().splitlines()
        except OSError as e:
            errors.append(f"Read failed for {np}: {e}")
            continue

        new_content, herr = apply_hunks_to_lines(orig, p.hunks, np)
        if herr:
            errors.append(herr)
            continue
        try:
            with open(abs_target, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_content)
            rel = os.path.relpath(abs_target, repo_root).replace("\\", "/")
            written[rel] = new_content
        except OSError as e:
            errors.append(f"Write failed for {np}: {e}")
    return written, errors



# ---- planning and applying (policy-aware) -----------------------------------


@dataclass(frozen=True)
class PlannedWrite:
    rel: str
    abs_path: str
    content: str
    kind: str  # "ordinary" | "protected" | "blocked"
    reason: str
    is_new: bool
    size_bytes: int
    source: str  # "file" | "diff"


@dataclass
class WritePlan:
    items: List[PlannedWrite] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def _size(text: str) -> int:
    return len(text.encode("utf-8", errors="replace"))


def _blocked(raw: str, reason: str, source: str, rel: str = "", abs_path: str = "") -> PlannedWrite:
    return PlannedWrite(
        rel=rel or raw,
        abs_path=abs_path,
        content="",
        kind="blocked",
        reason=reason,
        is_new=False,
        size_bytes=0,
        source=source,
    )


def _find_symlink(root_real: str, rel: str) -> Optional[str]:
    """Return the first existing symlink component of ``root_real/rel``, else None."""
    cur = root_real
    for seg in rel.split("/"):
        cur = os.path.join(cur, seg)
        if os.path.islink(cur):
            return cur
        if not os.path.lexists(cur):
            break
    return None


def _resolve_rel(repo_root: str, raw: str) -> Tuple[Optional[str], str]:
    """Normalize ``raw`` to a workspace-relative POSIX path, or (None, reason)."""
    norm, why = normalize_model_path(raw)
    if norm is None:
        return None, why
    if not norm.startswith("/"):
        return norm, ""
    for base in {os.path.realpath(repo_root), os.path.abspath(repo_root)}:
        b = base.replace("\\", "/").rstrip("/")
        if norm.startswith(b + "/"):
            return norm[len(b) + 1 :], ""
    return None, "path is outside the workspace"


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _classify(root_real: str, rel: str, content: str, source: str, *, require_existing: bool) -> PlannedWrite:
    abs_path = os.path.join(root_real, *rel.split("/"))
    link = _find_symlink(root_real, rel)
    if link:
        return _blocked(rel, "path contains a symlink", source, rel, abs_path)
    exists = os.path.lexists(abs_path)
    if os.path.isdir(abs_path):
        return _blocked(rel, "target is a directory", source, rel, abs_path)
    if exists and not os.path.isfile(abs_path):
        return _blocked(rel, "target is not a regular file", source, rel, abs_path)
    if require_existing and not exists:
        return _blocked(rel, "diff target does not exist (use FILE: for new files)", source, rel, abs_path)
    old_text = _read_text(abs_path) if exists else None
    why = protected_reason(rel, old_text=old_text, new_text=content, is_new=not exists)
    return PlannedWrite(
        rel=rel,
        abs_path=abs_path,
        content=content,
        kind="protected" if why else "ordinary",
        reason=why or "",
        is_new=not exists,
        size_bytes=_size(content),
        source=source,
    )


def plan_writes(repo_root: str, file_map: Dict[str, str], diff_text: str = "") -> WritePlan:
    """Classify every model write as ordinary / protected / blocked. Writes nothing."""
    root_real = os.path.realpath(repo_root)
    plan = WritePlan()

    for raw, content in file_map.items():
        rel, why = _resolve_rel(repo_root, raw)
        if rel is None:
            plan.items.append(_blocked(raw, why, "file"))
            continue
        plan.items.append(_classify(root_real, rel, content or "", "file", require_existing=False))

    if (diff_text or "").strip():
        patches = parse_unified_diff(diff_text)
        if not patches:
            plan.errors.append("No unified diff file patches were detected.")
        for p in patches:
            plan.items.append(_plan_diff_patch(repo_root, root_real, p))

    seen: Dict[str, int] = {}
    for it in plan.items:
        seen[it.rel.casefold()] = seen.get(it.rel.casefold(), 0) + 1
    plan.items = [
        replace(it, kind="blocked", reason="duplicate target in one response")
        if seen[it.rel.casefold()] > 1 and it.rel
        else it
        for it in plan.items
    ]
    return plan


def _diff_path(path: str) -> str:
    return _normalize_diff_path((path or "").split("\t")[0])


def _plan_diff_patch(repo_root: str, root_real: str, p: UnifiedDiffFilePatch) -> PlannedWrite:
    raw_old = (p.old_path or "").split("\t")[0].strip()
    raw_new = (p.new_path or "").split("\t")[0].strip()
    label = _diff_path(raw_new) or _diff_path(raw_old)
    if "/dev/null" in (raw_old, raw_new) or "NUL" in (raw_old, raw_new):
        return _blocked(label, "diff deletes or creates a file (use FILE: for new files)", "diff")
    old_p, new_p = _diff_path(raw_old), _diff_path(raw_new)
    if old_p != new_p:
        return _blocked(new_p, f"diff renames a file ({old_p} -> {new_p})", "diff")
    rel, why = _resolve_rel(repo_root, new_p)
    if rel is None:
        return _blocked(new_p, why, "diff")
    if not p.hunks or not any(h.lines for h in p.hunks):
        return _blocked(rel, "diff has no hunks", "diff", rel)
    abs_path = os.path.join(root_real, *rel.split("/"))
    pre = _classify(root_real, rel, "", "diff", require_existing=True)
    if pre.kind == "blocked":
        return pre
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            orig = f.read().splitlines()
    except OSError as e:
        return _blocked(rel, f"read failed: {e}", "diff", rel, abs_path)
    new_text, err = apply_hunks_to_lines(orig, p.hunks, rel)
    if err or new_text is None:
        return _blocked(rel, err or "hunks do not apply", "diff", rel, abs_path)
    return _classify(root_real, rel, new_text, "diff", require_existing=True)


def _revalidate_parent(root_real: str, rel: str) -> Optional[str]:
    """Return an error string when the target's directory chain is unsafe."""
    link = _find_symlink(root_real, rel)
    if link:
        return f"refused: symlink in path ({link})"
    parent_rel = os.path.dirname(rel)
    expected = os.path.normpath(os.path.join(root_real, *parent_rel.split("/"))) if parent_rel else root_real
    parent = expected
    if os.path.lexists(parent):
        if os.path.realpath(parent) != expected:
            return "refused: parent directory resolves elsewhere"
    return None


def _fd_writes_supported() -> bool:
    """True when the descriptor-based write can be used (POSIX with dir_fd support)."""
    # os.replace accepts dir fds wherever os.rename does (it is not listed itself).
    needed = (os.open, os.mkdir, os.stat, os.unlink, os.rename)
    return (
        hasattr(os, "O_DIRECTORY")
        and hasattr(os, "O_NOFOLLOW")
        and all(f in os.supports_dir_fd for f in needed)
        and os.stat in os.supports_follow_symlinks
    )


def _write_atomic_fd(root_real: str, rel: str, content: str) -> None:
    """Write ``rel`` under ``root_real`` without ever following a symlink.

    Every directory is opened relative to its parent descriptor with
    ``O_NOFOLLOW``, so a component swapped for a symlink after validation is
    refused instead of followed. The temp file is created and renamed through
    the final directory descriptor.
    """
    parts = rel.split("/")
    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fds: List[int] = []
    tmpname = ""
    cur = -1
    try:
        cur = os.open(root_real, os.O_RDONLY | os.O_DIRECTORY)
        fds.append(cur)
        for name in parts[:-1]:
            try:
                nxt = os.open(name, dir_flags, dir_fd=cur)
            except FileNotFoundError:
                os.mkdir(name, 0o755, dir_fd=cur)
                nxt = os.open(name, dir_flags, dir_fd=cur)
            fds.append(nxt)
            cur = nxt
        final = parts[-1]
        mode = 0o644
        try:
            st = os.stat(final, dir_fd=cur, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        if st is not None:
            if stat.S_ISLNK(st.st_mode):
                raise OSError("target is a symlink")
            if not stat.S_ISREG(st.st_mode):
                raise OSError("target is not a regular file")
            mode = stat.S_IMODE(st.st_mode)
        tmpname = f".clogem-write-{os.getpid()}-{secrets.token_hex(8)}.tmp"
        tfd = os.open(
            tmpname, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=cur
        )
        with os.fdopen(tfd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode)
        os.replace(tmpname, final, src_dir_fd=cur, dst_dir_fd=cur)
        tmpname = ""
    except BaseException:
        if tmpname and cur >= 0:
            try:
                os.unlink(tmpname, dir_fd=cur)
            except OSError:
                pass
        raise
    finally:
        for fd in reversed(fds):
            try:
                os.close(fd)
            except OSError:
                pass


def _write_atomic_path(root_real: str, rel: str, content: str) -> None:
    """Path-based fallback for platforms without ``dir_fd`` support (e.g. Windows).

    It is exposed to a check-then-use race that the descriptor-based version avoids.
    """
    target = os.path.join(root_real, *rel.split("/"))
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    expected = os.path.normpath(parent)
    if os.path.realpath(parent) != expected:
        raise OSError("parent directory resolves elsewhere")
    if os.path.islink(target):
        raise OSError("target is a symlink")
    mode = 0o644
    if os.path.exists(target):
        mode = stat.S_IMODE(os.stat(target).st_mode)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".clogem-write-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_atomic(root_real: str, rel: str, content: str) -> None:
    if _fd_writes_supported():
        _write_atomic_fd(root_real, rel, content)
    else:
        _write_atomic_path(root_real, rel, content)


def apply_planned_writes(
    repo_root: str, items: Iterable[PlannedWrite]
) -> Tuple[Dict[str, str], List[str]]:
    """Write the (already approved) items. Blocked items are refused.

    Everything is revalidated immediately before each write, including the
    protected-path policy, which is recomputed from the file on disk rather
    than trusted from ``item.kind``.
    """
    root_real = os.path.realpath(repo_root)
    written: Dict[str, str] = {}
    errors: List[str] = []
    for it in items:
        if it.kind == "blocked":
            errors.append(f"Refused blocked write '{it.rel}': {it.reason}")
            continue
        norm, why = normalize_model_path(it.rel)
        if norm is None or why or norm != it.rel:
            errors.append(f"Refused write '{it.rel}': invalid path")
            continue
        abs_path = os.path.join(root_real, *it.rel.split("/"))
        old_text = _read_text(abs_path) if os.path.lexists(abs_path) else None
        why_protected = protected_reason(
            it.rel, old_text=old_text, new_text=it.content, is_new=old_text is None
        )
        if why_protected and it.kind != "protected":
            errors.append(
                f"Refused write '{it.rel}': protected path ({why_protected}) was not approved as protected"
            )
            continue
        bad = _revalidate_parent(root_real, it.rel)
        if bad:
            errors.append(f"Refused write '{it.rel}': {bad}")
            continue
        try:
            _write_atomic(root_real, it.rel, it.content)
        except OSError as e:
            errors.append(f"Write failed for {it.rel}: {e}")
            continue
        written[it.rel] = it.content
    return written, errors
