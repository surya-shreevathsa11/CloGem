from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, List, Set, Tuple

from clogem.core.config import Settings
from clogem.context.frontend_detection import detect_frontend_heavy_task, detect_frontend_task
from clogem.context.graph import build_symbol_dependency_context_from_source_files
from clogem.core.logging_utils import get_logger
from clogem.context.repo_awareness import AutoRepoContextConfig, auto_repo_context_block_for_task

logger = get_logger(__name__)


def expand_rag_context_with_symbols(
    rag_chunks: List[str],
    *,
    repo_root: str,
    max_symbols: int = 12,
    max_chars: int = 3500,
) -> str:
    """
    Sym-RAG:
    1) take vector-retrieved text chunks
    2) extract potential class/function names
    3) resolve definitions with SymbolIndex
    4) append snippets to build context
    """
    if not rag_chunks:
        return ""
    try:
        from clogem.context.symbols import SymbolIndex
    except Exception:
        logger.debug("SymbolIndex import failed during Sym-RAG expansion", exc_info=True)
        return ""

    # Symbol candidates from class-like and function-call-like patterns.
    candidates: List[str] = []
    seen: Set[str] = set()
    for chunk in rag_chunks:
        for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]{2,})\b", chunk or ""):
            s = (m.group(1) or "").strip()
            if s and s not in seen:
                seen.add(s)
                candidates.append(s)
        for m in re.finditer(r"\b([a-z_][a-z0-9_]{2,})\s*\(", chunk or ""):
            s = (m.group(1) or "").strip()
            if s and s not in seen:
                seen.add(s)
                candidates.append(s)

    stop = {
        "return",
        "import",
        "from",
        "class",
        "function",
        "const",
        "let",
        "var",
        "true",
        "false",
        "none",
        "null",
        "print",
        "raise",
    }
    candidates = [c for c in candidates if c.lower() not in stop]
    if not candidates:
        return ""

    idx = SymbolIndex(repo_root)
    parts: List[str] = []
    used_loc: Set[Tuple[str, int]] = set()
    total = 0
    remaining = max(1, int(max_symbols))
    limit_chars = max(1, int(max_chars))

    for sym in candidates:
        if remaining <= 0 or total >= limit_chars:
            break
        rs = idx.resolve_symbol_to_snippet(sym, context_lines=14, max_chars=1200)
        if rs is None:
            continue
        loc = (rs.tag.path, rs.tag.line)
        if loc in used_loc:
            continue
        used_loc.add(loc)
        rel = rs.tag.path
        try:
            rel = os.path.relpath(rs.tag.path, repo_root).replace("\\", "/")
        except ValueError:
            pass
        block = (
            f"### {sym} -> {rel}:{rs.tag.line}\n"
            f"```{os.path.splitext(rel)[1].lstrip('.')}\n{rs.snippet}\n```\n"
        )
        if total + len(block) > limit_chars:
            break
        parts.append(block)
        total += len(block)
        remaining -= 1

    if not parts:
        return ""
    return "## Sym-RAG symbol definitions\n\n" + "\n".join(parts).strip()


def build_context_blocks(
    *,
    task: str,
    task_clean: str,
    repo_root: str,
    mention_pattern: Any,
    resolve_mention_path: Any,
    mention_roots_list: Any,
    path_allowed_for_mention: Any,
) -> Tuple[str, str]:
    settings = Settings.from_env()

    def _format_rag_rows(rows: List[dict], max_chars: int) -> str:
        parts: List[str] = []
        total = 0
        limit = max(1, int(max_chars))
        for r in rows:
            if total >= limit:
                break
            path = (r.get("path") or "").strip()
            text = (r.get("text") or "").strip()
            if not path or not text:
                continue
            snippet = "\n".join(text.splitlines()[:160]).strip()
            if not snippet:
                continue
            block = f"### {path}\n```\n{snippet}\n```\n"
            if total + len(block) > limit:
                break
            parts.append(block)
            total += len(block)
        return "\n".join(parts).strip()

    auto_repo_context_on = settings.auto_repo_context
    auto_repo_max_chars = settings.auto_repo_context_max_chars
    auto_repo_max_files = settings.auto_repo_context_max_files
    auto_repo_max_depth = settings.auto_repo_context_max_depth

    auto_context_block = ""
    if auto_repo_context_on:
        try:
            vector_rag_on = settings.vector_rag
            if vector_rag_on:
                try:
                    from clogem.context.vector_index import (
                        VectorIndexConfig,
                        semantic_search_repo,
                    )
                    vector_cfg = VectorIndexConfig(
                        enabled=True,
                        rebuild=settings.vector_rebuild,
                        allow_download=settings.vector_allow_download,
                        top_k=settings.vector_top_k,
                        max_context_chars=auto_repo_max_chars,
                        max_chunk_chars=settings.vector_chunk_chars,
                    )
                    rag_rows = semantic_search_repo(
                        repo_root=repo_root,
                        task=task_clean,
                        config=vector_cfg,
                    )
                    auto_context_block = _format_rag_rows(
                        rag_rows, max_chars=auto_repo_max_chars
                    )
                    sym_rag_on = settings.sym_rag
                    if sym_rag_on and rag_rows:
                        rag_chunks = [
                            (r.get("text") or "").strip()
                            for r in rag_rows
                            if isinstance(r, dict)
                        ]
                        sym_block = expand_rag_context_with_symbols(
                            rag_chunks,
                            repo_root=repo_root,
                            max_symbols=settings.sym_rag_max_symbols,
                            max_chars=settings.sym_rag_max_chars,
                        )
                        if sym_block:
                            auto_context_block = (
                                (auto_context_block + "\n\n" if auto_context_block else "")
                                + sym_block
                            )
                except Exception:
                    logger.debug("Vector RAG context expansion failed", exc_info=True)
                    auto_context_block = ""
            if not auto_context_block:
                auto_context_block = auto_repo_context_block_for_task(
                    task=task_clean,
                    repo_root=repo_root,
                    config=AutoRepoContextConfig(
                        enabled=True,
                        max_chars=auto_repo_max_chars,
                        max_files=auto_repo_max_files,
                        max_depth=auto_repo_max_depth,
                    ),
                )
        except Exception:
            logger.debug("Auto repo context build failed", exc_info=True)
            auto_context_block = ""

    symbol_dep_context_on = settings.symbol_dep_context
    symbol_dep_context_block = ""
    if symbol_dep_context_on:
        try:
            symbol_index_enabled = settings.symbol_index
            if symbol_index_enabled:
                from clogem.context.symbols import SymbolIndex

                def _extract_mentioned_source_files(raw_task: str) -> List[str]:
                    files: List[str] = []
                    for m in mention_pattern.finditer(raw_task or ""):
                        p = m.group(1) or m.group(2) or m.group(3)
                        if not p:
                            continue
                        abs_p = resolve_mention_path(p.strip())
                        if not abs_p:
                            continue
                        roots = mention_roots_list()
                        if not path_allowed_for_mention(abs_p, roots):
                            continue
                        if os.path.isfile(abs_p) and abs_p.lower().endswith(
                            (".py", ".js", ".ts", ".tsx", ".jsx")
                        ):
                            files.append(os.path.realpath(abs_p))
                    out: List[str] = []
                    seen: Set[str] = set()
                    for f in files:
                        if f in seen:
                            continue
                        seen.add(f)
                        out.append(f)
                    return out

                source_files = _extract_mentioned_source_files(task or "")
                if source_files:
                    idx = SymbolIndex(repo_root)
                    symbol_dep_context_block = build_symbol_dependency_context_from_source_files(
                        repo_root=repo_root,
                        source_files=source_files,
                        symbol_index=idx,
                        max_symbols=settings.symbol_dep_max_symbols,
                        max_chars=settings.symbol_dep_max_chars,
                    )
        except Exception:
            logger.debug("Symbol dependency context build failed", exc_info=True)
            symbol_dep_context_block = ""

    return auto_context_block, symbol_dep_context_block


@dataclass(frozen=True)
class FrontendContext:
    """What the build knows about a UI-oriented task."""

    frontend_detected: bool
    frontend_heavy: bool
    rules_block: str


def frontend_context_for_task(task_clean: str, frontend_rules: str) -> FrontendContext:
    """
    Detect UI work and, for explicit frontend-heavy toolchains, return the
    strict frontend rules to add to the build prompts.
    """
    detected = bool(detect_frontend_task(task_clean))
    heavy = bool(detect_frontend_heavy_task(task_clean))
    rules = (frontend_rules or "").strip()
    block = ""
    if heavy and rules:
        block = "\n\n## Frontend rules (strict)\n" + rules + "\n"
    return FrontendContext(
        frontend_detected=detected,
        frontend_heavy=heavy,
        rules_block=block,
    )
