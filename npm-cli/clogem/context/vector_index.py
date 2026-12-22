from __future__ import annotations

import os
import json
import hashlib
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from clogem.core.filelock import FileLock
from clogem.core.paths import ensure_private_dir, repo_state_dir
from clogem.context.sensitive_paths import (
    EXCLUDED_DIR_NAMES,
    is_safe_source_file,
    is_sensitive_relpath,
    is_within_repo,
)


_INDEX_DIRNAME = "vector_db"
_TABLE_NAME = "code_chunks"
_MANIFEST_SCHEMA = 2
_DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_DEFAULT_MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
_DEFAULT_INCLUDE_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".md", ".css", ".html", ".json"}
_DEFAULT_STALE_CHECK_SECS = 5.0
_EMBED_BATCH = 32
_EMBED_SLICE = 512
_DELETE_SLICE = 200
_EMBEDDER_CACHE: Dict[Tuple[str, str], object] = {}
_REBUILT_INDEX_DIRS: Set[str] = set()

DEPS_MISSING_REASON = (
    'Vector dependencies missing. Install them with: pip install ".[vector]"'
)
MODEL_NOT_CACHED_REASON = (
    "Embedding model not downloaded. Set CLOGEM_VECTOR_ALLOW_DOWNLOAD=1 to "
    "download it once (about 90 MB), or run: clogem install vector"
)


def _clogem_version() -> str:
    try:
        from importlib.metadata import version

        return version("clogem")
    except Exception:
        return "dev"


def _hf_model_cached(model_name: str, revision: str) -> bool:
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(model_name, revision=revision, local_files_only=True)
        return True
    except Exception:
        return False


def _create_embedder(model_name: str, revision: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, revision=revision)


def _sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _chunk_text(text: str, *, max_chars: int = 2500) -> List[str]:
    """
    Split text into roughly `max_chars` character chunks.
    Uses paragraph-ish boundaries first to keep context readable.
    """
    if not text:
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    parts: List[str] = []
    cur: List[str] = []
    cur_len = 0

    for para in text.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        if cur_len + len(para) + 2 <= max_chars:
            cur.append(para)
            cur_len += len(para) + 2
            continue
        if cur:
            parts.append("\n\n".join(cur))
        # Paragraph itself may be huge; hard-chunk it.
        if len(para) <= max_chars:
            cur = [para]
            cur_len = len(para)
        else:
            for i in range(0, len(para), max_chars):
                parts.append(para[i : i + max_chars])
            cur = []
            cur_len = 0

    if cur:
        parts.append("\n\n".join(cur))
    # Final cleanup.
    return [p.strip() for p in parts if p.strip()]


def _safe_read_text(abs_path: str, max_bytes: int) -> str:
    try:
        with open(abs_path, "rb") as f:
            raw = f.read(max_bytes)
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _iter_source_files(
    repo_root: str,
    *,
    include_exts: Sequence[str],
    exclude_dirs: Optional[Sequence[str]] = None,
    max_bytes_per_file: int = 300_000,
) -> Iterable[str]:
    exclude = set(exclude_dirs or ()) | set(EXCLUDED_DIR_NAMES)
    include = set(e.lower() for e in include_exts)
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(d for d in dirs if d not in exclude)
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext not in include:
                continue
            fp = os.path.join(root, name)
            if is_sensitive_relpath(os.path.relpath(fp, repo_root)):
                continue
            if not is_safe_source_file(fp, repo_root):
                continue
            try:
                if os.path.getsize(fp) > max_bytes_per_file:
                    continue
            except OSError:
                continue
            yield fp


@dataclass(frozen=True)
class VectorIndexConfig:
    enabled: bool = False
    index_dir: Optional[str] = None
    model_name: str = _DEFAULT_MODEL
    model_revision: str = _DEFAULT_MODEL_REVISION
    allow_download: bool = False
    rebuild: bool = False
    top_k: int = 8
    max_chunk_chars: int = 2500
    max_file_bytes: int = 300_000
    max_context_chars: int = 8000
    include_exts: Tuple[str, ...] = tuple(sorted(_DEFAULT_INCLUDE_EXTS))


class VectorIndex:
    """
    Optional LanceDB + local embeddings for semantic retrieval.

    If dependencies are missing, the index is unavailable and callers must
    fall back to non-vector retrieval. `last_reason` explains why.
    """

    def __init__(self, repo_root: str, config: VectorIndexConfig) -> None:
        self.repo_root = os.path.abspath(repo_root)
        self.config = config
        self.index_dir = config.index_dir or str(
            repo_state_dir(self.repo_root) / _INDEX_DIRNAME
        )
        self.last_reason = ""
        self._embedder: Optional[object] = None
        self._cached_table: Optional[object] = None
        self._last_refresh_check_at = 0.0

    def is_available(self) -> bool:
        try:
            import lancedb  # noqa: F401
            import numpy  # noqa: F401
            from sentence_transformers import SentenceTransformer  # noqa: F401
        except Exception:
            return False
        return True

    def _model_cached(self) -> bool:
        return _hf_model_cached(self.config.model_name, self.config.model_revision)

    def _connect(self):
        import lancedb

        ensure_private_dir(self.index_dir)
        return lancedb.connect(self.index_dir)

    def _manifest_path(self) -> str:
        return os.path.join(self.index_dir, "manifest.json")

    def _meta(self) -> dict:
        return {
            "schema": _MANIFEST_SCHEMA,
            "model": self.config.model_name,
            "model_revision": self.config.model_revision,
            "chunk_chars": int(self.config.max_chunk_chars),
            "exts": sorted(e.lower() for e in self.config.include_exts),
            "clogem_version": _clogem_version(),
        }

    def _file_hash(self, abs_path: str) -> str:
        try:
            with open(abs_path, "rb") as f:
                raw = f.read(self.config.max_file_bytes)
            return hashlib.sha256(raw).hexdigest()
        except OSError:
            return ""

    def _current_manifest(self, old_files: Optional[Dict[str, dict]] = None) -> Dict[str, dict]:
        """Current file set as {rel: {h, m, s}}; reuses a stored hash when (m, s) match."""
        old_files = old_files
        if old_files is None:
            loaded = self._load_manifest()
            old_files = loaded["files"] if loaded and self._meta_matches(loaded) else {}
        out: Dict[str, dict] = {}
        idx_root = os.path.realpath(self.index_dir)
        for fp in _iter_source_files(
            self.repo_root,
            include_exts=self.config.include_exts,
            max_bytes_per_file=self.config.max_file_bytes,
        ):
            rp = os.path.realpath(fp)
            if rp == idx_root or rp.startswith(idx_root + os.sep):
                continue
            try:
                st = os.stat(fp)
            except OSError:
                continue
            rel = os.path.relpath(fp, self.repo_root).replace("\\", "/")
            prev = old_files.get(rel)
            if (
                isinstance(prev, dict)
                and prev.get("m") == st.st_mtime_ns
                and prev.get("s") == st.st_size
                and prev.get("h")
            ):
                h = prev["h"]
            else:
                h = self._file_hash(fp)
            if h:
                out[rel] = {"h": h, "m": st.st_mtime_ns, "s": st.st_size}
        return out

    def _load_manifest(self) -> Optional[dict]:
        p = self._manifest_path()
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
            return None
        return data

    def _meta_matches(self, manifest: dict) -> bool:
        meta = self._meta()
        return all(manifest.get(k) == v for k, v in meta.items())

    def _save_manifest(self, files: Dict[str, dict]) -> None:
        p = self._manifest_path()
        tmp = f"{p}.{os.getpid()}.tmp"
        try:
            ensure_private_dir(os.path.dirname(p))
            doc = dict(self._meta())
            doc["files"] = files
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp, p)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _index_is_stale(self) -> bool:
        if self.config.rebuild:
            return True
        old = self._load_manifest()
        if not old or not self._meta_matches(old):
            return True
        cur = self._current_manifest(old["files"])
        return {k: v["h"] for k, v in old["files"].items()} != {
            k: v["h"] for k, v in cur.items()
        }

    def _model_ready(self) -> bool:
        """True when the embedding model may be loaded; sets last_reason otherwise."""
        if not self.is_available():
            self.last_reason = DEPS_MISSING_REASON
            return False
        if not self.config.allow_download and not self._model_cached():
            self.last_reason = MODEL_NOT_CACHED_REASON
            return False
        return True

    def _load_embedder(self):
        if self._embedder is not None:
            return self._embedder
        key = (self.config.model_name, self.config.model_revision)
        cached = _EMBEDDER_CACHE.get(key)
        if cached is not None:
            self._embedder = cached
            return cached
        model = _create_embedder(*key)
        _EMBEDDER_CACHE[key] = model
        self._embedder = model
        return model

    @staticmethod
    def _as_list(vec) -> list:
        return vec.tolist() if hasattr(vec, "tolist") else list(vec)

    def _rows_for_files(self, rels: Sequence[str]) -> List[dict]:
        """Chunk and embed the given files (batched). Row: {id, path, chunk_index, text, embedding}."""
        pending: List[Tuple[str, int, str]] = []
        for rel in rels:
            text = _safe_read_text(
                os.path.join(self.repo_root, rel), max_bytes=self.config.max_file_bytes
            )
            if not text.strip():
                continue
            for ci, chunk in enumerate(
                _chunk_text(text, max_chars=self.config.max_chunk_chars)
            ):
                pending.append((rel, ci, chunk))
        if not pending:
            return []
        embedder = self._load_embedder()
        rows: List[dict] = []
        for i in range(0, len(pending), _EMBED_SLICE):
            part = pending[i : i + _EMBED_SLICE]
            embs = embedder.encode(
                [c for _, _, c in part],
                batch_size=_EMBED_BATCH,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
            for (rel, ci, chunk), emb in zip(part, embs):
                rows.append(
                    {
                        "id": f"{rel}#{ci}",
                        "path": rel,
                        "chunk_index": ci,
                        "text": chunk,
                        "embedding": self._as_list(emb),
                    }
                )
        return rows

    @staticmethod
    def _delete_paths(table, paths: Sequence[str]) -> None:
        paths = list(paths)
        for i in range(0, len(paths), _DELETE_SLICE):
            lit = ", ".join(_sql_quote(p) for p in paths[i : i + _DELETE_SLICE])
            table.delete(f"path IN ({lit})")

    def refresh(self) -> bool:
        """Build or incrementally update the index. Returns True if it changed."""
        if not self.config.enabled:
            return False
        self.last_reason = ""
        if not self._model_ready():
            return False
        try:
            ensure_private_dir(self.index_dir)
            with FileLock(os.path.join(self.index_dir, ".lock")):
                return self._refresh_locked()
        except TimeoutError:
            self.last_reason = "Vector index is locked by another clogem session."
        except Exception as e:  # never raise out of retrieval
            self.last_reason = f"Vector index unavailable: {e}".splitlines()[0]
        return False

    def _refresh_locked(self) -> bool:
        conn = self._connect()
        rebuild = self.config.rebuild and self.index_dir not in _REBUILT_INDEX_DIRS
        old = None if rebuild else self._load_manifest()
        meta_ok = old is not None and self._meta_matches(old)
        old_files: Dict[str, dict] = old["files"] if meta_ok else {}
        current = self._current_manifest(old_files)
        has_table = _TABLE_NAME in set(conn.table_names())
        table = None
        if meta_ok and has_table:
            try:
                table = conn.open_table(_TABLE_NAME)
            except Exception:
                table = None

        changed = False
        if table is None:
            if has_table:
                conn.drop_table(_TABLE_NAME)
            rows = self._rows_for_files(list(current)) if current else []
            if rows:
                table = conn.create_table(_TABLE_NAME, data=rows)
            changed = bool(rows) or bool(old_files)
        else:
            gone = [r for r in old_files if r not in current]
            edited = [
                r for r, v in current.items() if r in old_files and old_files[r].get("h") != v["h"]
            ]
            added = [r for r in current if r not in old_files]
            if gone or edited:
                self._delete_paths(table, gone + edited)
            rows = self._rows_for_files(edited + added) if (edited or added) else []
            if rows:
                table.add(rows)
            changed = bool(gone or edited or added)
        if rebuild:
            _REBUILT_INDEX_DIRS.add(self.index_dir)
        if changed or not meta_ok or current != old_files:
            self._save_manifest(current)
        self._cached_table = table
        self._last_refresh_check_at = time.monotonic()
        return changed

    def build_or_load(self) -> Optional[object]:
        if not self.config.enabled:
            return None
        if self._cached_table is not None and not self.config.rebuild:
            now = time.monotonic()
            if (now - self._last_refresh_check_at) < _DEFAULT_STALE_CHECK_SECS:
                return self._cached_table
        self.refresh()
        return self._cached_table

    def query(self, task: str) -> List[dict]:
        self.last_reason = ""
        if not self.config.enabled:
            return []
        if not task or not task.strip():
            return []

        table = self.build_or_load()
        if table is None:
            return []

        try:
            embedder = self._load_embedder()
            q_emb = self._as_list(
                embedder.encode(
                    task,
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                )
            )
        except Exception as e:
            self.last_reason = f"Embedding model unavailable: {e}".splitlines()[0]
            return []

        try:
            res = table.search(q_emb).limit(int(self.config.top_k)).to_list()
        except Exception:
            # Some LanceDB versions use table.search(vectors=...) API.
            try:
                res = (
                    table.search(queries=[q_emb])
                    .limit(int(self.config.top_k))
                    .to_list()
                )
            except Exception:
                return []

        out = []
        for r in res or []:
            rel = str((r or {}).get("path") or "")
            if rel and is_within_repo(os.path.join(self.repo_root, rel), self.repo_root):
                out.append(r)
        return out


def semantic_repo_context_block_for_task(
    repo_root: str, task: str, config: VectorIndexConfig
) -> str:
    """
    Return a small context block using LanceDB semantic retrieval.
    Falls back to empty string when unavailable.
    """
    idx = VectorIndex(repo_root, config)
    rows = idx.query(task)
    if not rows:
        return ""

    parts: List[str] = []
    total = 0
    max_chars = max(1, int(config.max_context_chars))

    for r in rows:
        if total >= max_chars:
            break
        path = (r.get("path") or "").strip()
        text = (r.get("text") or "").strip()
        if not path or not text:
            continue
        # Keep each snippet bounded.
        snippet = "\n".join(text.splitlines()[:160])
        block = f"### {path}\n```\n{snippet}\n```\n"
        if total + len(block) > max_chars:
            break
        parts.append(block)
        total += len(block)

    return "\n".join(parts).strip()


def semantic_search_repo_ex(
    repo_root: str, task: str, config: VectorIndexConfig
) -> Tuple[List[dict], str]:
    """Like semantic_search_repo but also returns why retrieval was unavailable ('' if fine)."""
    idx = VectorIndex(repo_root, config)
    rows = idx.query(task)
    return rows, idx.last_reason


def semantic_search_repo(
    repo_root: str, task: str, config: VectorIndexConfig
) -> List[dict]:
    return semantic_search_repo_ex(repo_root, task, config)[0]


def get_index_status(repo_root: str) -> dict:
    """Return diagnostic status for the vector index (for /rag/status)."""
    repo_root = os.path.abspath(repo_root)
    index_dir = str(repo_state_dir(repo_root) / _INDEX_DIRNAME)
    manifest_path = os.path.join(index_dir, "manifest.json")
    defaults = VectorIndexConfig()
    deps_ok = False
    deps_error = ""
    try:
        import lancedb  # noqa: F401
        from sentence_transformers import SentenceTransformer  # noqa: F401

        deps_ok = True
    except Exception as e:
        deps_error = str(e)

    manifest_count = 0
    manifest_mtime: Optional[float] = None
    model = defaults.model_name
    revision = defaults.model_revision
    schema = _MANIFEST_SCHEMA
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                files = data.get("files")
                manifest_count = len(files) if isinstance(files, dict) else 0
                model = str(data.get("model") or model)
                revision = str(data.get("model_revision") or revision)
                schema = data.get("schema", schema)
            manifest_mtime = os.path.getmtime(manifest_path)
        except Exception:
            pass

    model_available = _hf_model_cached(model, revision)
    if not deps_ok:
        reason = DEPS_MISSING_REASON
    elif not model_available:
        reason = MODEL_NOT_CACHED_REASON
    else:
        reason = ""

    return {
        "index_dir": index_dir,
        "manifest_path": manifest_path,
        "manifest_file_count": manifest_count,
        "manifest_mtime": manifest_mtime,
        "deps_available": deps_ok,
        "deps_error": deps_error,
        "index_exists": os.path.isdir(index_dir),
        "model": model,
        "model_revision": revision,
        "schema": schema,
        "model_available": model_available,
        "reason": reason,
    }


def warm_vector_index(
    repo_root: str, *, rebuild: bool = False, allow_download: bool = False
) -> None:
    """Background-friendly index refresh; logs failures at debug only."""
    from clogem.core.logging_utils import get_logger

    logger = get_logger(__name__)
    try:
        cfg = VectorIndexConfig(
            enabled=True, rebuild=rebuild, allow_download=allow_download
        )
        idx = VectorIndex(repo_root, cfg)
        idx.refresh()
        if idx.last_reason:
            logger.debug("Vector index warmup skipped: %s", idx.last_reason)
    except Exception:
        logger.debug("Vector index warmup failed", exc_info=True)
