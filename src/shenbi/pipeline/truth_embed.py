"""Route B: float32 embedding store with numpy cosine similarity.

Spec §7.3-7.4. Stores text chunks and their float32 embeddings in a SQLite
database; retrieval uses vectorized numpy cosine similarity. The embedding
*model* (``sentence_transformers`` with ``bge-large-zh``) is optional: when it
is unavailable, :func:`is_embed_available` returns ``False`` and
:func:`embed_and_store` returns ``False`` so the orchestrator can mark
``route_b_degraded: true`` in pipeline-state.json (§7.3 degradation path).

``sentence_transformers`` is loaded dynamically via :mod:`importlib` so that the
optional dependency is never imported at module level — this keeps both the
framework import-safe and the type checkers (mypy/basedpyright) clean.

Chunk types (§7.4): ``chapter_summary``, ``arc_synthesis``,
``character_arc``, ``hook``, ``rule``, ``volume_summary``. These are stored as
opaque strings; this module does not validate chunk_type values, leaving that
to the orchestrator.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shenbi.logging import get_logger

log = get_logger(__name__)

# Chunk types recognised by §7.4. Exposed for callers that want to enumerate
# valid values, but upsert/search do NOT enforce membership.
CHUNK_TYPES: frozenset[str] = frozenset(
    {"chapter_summary", "arc_synthesis", "character_arc", "hook", "rule", "volume_summary"}
)


@dataclass
class EmbeddingResult:
    """A single stored embedding chunk, optionally scored by similarity.

    Attributes:
        chunk_id: Primary key (caller-assigned, e.g. ``summary-ch001``).
        source_file: Truth file the chunk was extracted from.
        chunk_type: One of §7.4's chunk types (stored verbatim, not enforced).
        chapter_ref: Chapter number the chunk is anchored to, or ``None``.
        entity_refs: JSON list of referenced entity ids (e.g. ``'["Hero"]'``).
        text: The chunk's prose content.
        embedding: Raw float32 bytes (struct-packed, native endian).
        similarity: Cosine similarity to the query vector (0.0 on direct get).
    """

    chunk_id: str
    source_file: str
    chunk_type: str
    chapter_ref: int | None
    entity_refs: str
    text: str
    embedding: bytes
    similarity: float = 0.0


def _row_to_result(row: Any, similarity: float = 0.0) -> EmbeddingResult:
    """Build an EmbeddingResult from a 7-column sqlite row tuple.

    Columns (in SELECT order): chunk_id, source_file, chunk_type, chapter_ref,
    entity_refs, text, embedding. Using explicit indices rather than ``*row``
    keeps the type checkers happy (sqlite rows are ``tuple[Any, ...]``).
    """
    return EmbeddingResult(
        chunk_id=row[0],
        source_file=row[1],
        chunk_type=row[2],
        chapter_ref=row[3],
        entity_refs=row[4],
        text=row[5],
        embedding=row[6],
        similarity=similarity,
    )


def is_embed_available() -> bool:
    """Return True iff sentence_transformers is installed.

    Uses importlib.util.find_spec so the optional dependency is never
    imported at module level. This is the section 7.3 gate: callers check
    it before attempting to embed, and set route_b_degraded when False.

    Install with: uv sync --extra embeddings (or --group dev for full dev env)
    """
    available = importlib.util.find_spec("sentence_transformers") is not None
    if not available:
        log.info("route_b_disabled", hint="Install with: uv sync --extra embeddings")
    return available


_MODEL_LOCK = threading.Lock()
# holder dict (avoids ``global``): {"model": singleton | None,
# "neg_until": time.monotonic() retry-suppression deadline}
_model_state: dict[str, Any] = {"model": None, "neg_until": 0.0}
_NEG_CACHE_TTL_S = 600.0
# Single source of truth for the model repo id: every construction call and
# the hub probe use it, so the probe always asks about exactly the repo the
# constructor fetches (review r-20270102-01 I1 — the probe previously
# duplicated the literal). followups/17 turns this into a config-driven name.
_MODEL_REPO_ID = "bge-large-zh"
# Offline-first construction (followups/14): the default reads the local HF
# cache only, so an unreachable / packet-dropping huggingface.co degrades
# into the negative cache in seconds instead of stalling on hub retries past
# every caller's timeout budget. Downloading is opt-in and probe-gated.
_ALLOW_DOWNLOAD_ENV = "SHENBI_EMBED_ALLOW_DOWNLOAD"
_PROBE_TIMEOUT_S = 5.0


def _download_allowed() -> bool:
    """Return True iff ``SHENBI_EMBED_ALLOW_DOWNLOAD`` opts into downloads."""
    return os.environ.get(_ALLOW_DOWNLOAD_ENV, "").strip().lower() in {"1", "true", "yes"}


def _probe_hf_hub(repo_id: str) -> str | None:
    """Probe HF Hub availability of ``repo_id`` with a short timeout.

    Returns None only when the hub answers within ``_PROBE_TIMEOUT_S``; every
    failure (offline env, DNS failure, blackhole, slow hub, hub not
    installed) returns a short reason string so the caller degrades fast
    instead of hanging in download retries and the operator can tell which
    door failed (review r-20270102-01 M2). The probe is the only bounded step
    of the opt-in download path: the online construction that follows it is
    limited by the hub library's per-request timeouts and has no total
    download budget (review r-20270102-01 M1), which is why downloading
    stays opt-in.
    """
    try:
        hf = importlib.import_module("huggingface_hub")
    except Exception as e:
        return f"import huggingface_hub failed: {type(e).__name__}: {e}"
    try:
        hf.HfApi().model_info(repo_id, timeout=_PROBE_TIMEOUT_S)
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return None


def _cache_construction_failure(
    error: Exception, *, stage: str, probe_reason: str | None = None
) -> None:
    """Latch the negative cache for ``_NEG_CACHE_TTL_S`` and log once.

    The warning names the failing stage, the probe's failure reason (when the
    opt-in download path got that far) and a remedy (review r-20270102-01
    M2): an operator should be able to tell "offline by policy, local cache
    empty" from "hub unreachable" without reading the source.
    """
    _model_state["neg_until"] = time.monotonic() + _NEG_CACHE_TTL_S
    if stage == "online_construct":
        hint = "hub answered but the online construction failed; pre-seed the local HF cache or retry later"
    elif _download_allowed():
        hint = "hub probe did not answer; pre-seed the local HF cache or check hub reachability"
    else:
        hint = (
            f"pre-seed the local HF cache, or export {_ALLOW_DOWNLOAD_ENV}=1 to allow hub downloads"
        )
    log.warning(
        "embed_model_unavailable_cached",
        error=str(error),
        stage=stage,
        probe_reason=probe_reason,
        ttl_s=_NEG_CACHE_TTL_S,
        hint=hint,
    )


def get_shared_model() -> Any | None:
    """Process-level ``bge-large-zh`` singleton with TTL negative cache.

    T1603/F328 (C28 R2b): ``SentenceTransformer`` construction retries the HF
    download on every call — in a degraded (offline / 401) environment each
    chapter assembly paid 0.3-3.5s; genesis re-instantiated per hook/rule
    entry. Construction failure is remembered for ``_NEG_CACHE_TTL_S`` so the
    chapter loop does not re-pay it every assembly. ``None`` means
    unavailable-or-cached-fail. Construction points are sequential today
    (``_route_b`` / genesis); the lock is defensive.

    Offline-first (followups/14): the default construction passes
    ``local_files_only=True`` — the local HF cache is read but no network is
    touched, so a blackholed huggingface.co degrades into the negative cache
    in seconds instead of stalling past the pytest-timeout / chapter-loop
    budgets. Set ``SHENBI_EMBED_ALLOW_DOWNLOAD=1`` to allow downloading on a
    local-cache miss: the hub is then probed about exactly ``_MODEL_REPO_ID``
    — the same id the constructor fetches, so the branch can never download a
    different repo than it builds (review r-20270102-01 I1) — with the short
    ``_PROBE_TIMEOUT_S`` timeout, and a probe failure lands in the same
    ``_NEG_CACHE_TTL_S`` suppression. The probe is the only bounded step of
    that opt-in path: the online construction afterwards is limited by the
    hub library's per-request timeouts and has no total download budget
    (review r-20270102-01 M1), so the opt-in is for environments that accept
    a cold download's cost.
    """
    model = _model_state["model"]
    if model is not None:
        return model
    if time.monotonic() < _model_state["neg_until"]:
        return None
    with _MODEL_LOCK:
        model = _model_state["model"]
        if model is not None:
            return model
        if time.monotonic() < _model_state["neg_until"]:
            return None
        try:
            st = importlib.import_module("sentence_transformers")
        except Exception as e:
            _cache_construction_failure(e, stage="import")
            return None
        try:
            model = st.SentenceTransformer(_MODEL_REPO_ID, local_files_only=True)
        except Exception as e:
            if not _download_allowed():
                _cache_construction_failure(e, stage="local_construct")
                return None
            probe_reason = _probe_hf_hub(_MODEL_REPO_ID)
            if probe_reason is not None:
                _cache_construction_failure(e, stage="probe", probe_reason=probe_reason)
                return None
            try:
                model = st.SentenceTransformer(_MODEL_REPO_ID, local_files_only=False)
            except Exception as online_error:
                _cache_construction_failure(online_error, stage="online_construct")
                return None
        _model_state["model"] = model
    return model


def embed_and_store(
    store: EmbeddingStore,
    text: str,
    chunk_id: str,
    source_file: str,
    chunk_type: str,
    chapter_ref: int | None = None,
    entity_refs: str = "[]",
) -> bool:
    """Embed ``text`` with ``bge-large-zh`` and store it in ``store``.

    Returns ``True`` on success, ``False`` if the model is unavailable or
    encoding fails (§7.3 degradation: the orchestrator then marks
    ``route_b_degraded`` and Routes A+C continue). Called by the orchestrator
    after state-settling (to embed chapter summaries) and after memory-distill
    (to embed arc syntheses). Uses the process singleton (C28 R2b) — no
    per-call model construction. Construction failure now logs one
    ``embed_model_unavailable_cached`` warning per TTL window and per-chunk
    ``route_b_unavailable`` info rows (was: per-chunk ``embed_failed``).
    """
    if not is_embed_available():
        log.info("route_b_unavailable", chunk_id=chunk_id)
        return False
    model = get_shared_model()
    if model is None:
        log.info("route_b_unavailable", chunk_id=chunk_id)
        return False
    try:
        vec = model.encode(text).astype("<f4").tobytes()
    except Exception as e:
        log.warning("embed_failed", chunk_id=chunk_id, error=str(e))
        return False
    store.upsert(chunk_id, source_file, chunk_type, chapter_ref, entity_refs, text, vec)
    return True


class EmbeddingStore:
    """SQLite-backed store of float32 embedding chunks.

    Each row is one chunk (§7.4): an id, provenance metadata, the text, and
    the embedding as a raw float32 BLOB. Retrieval decodes BLOBs back to numpy
    arrays and ranks by cosine similarity to the query vector.
    """

    def __init__(self, db_path: Path | str) -> None:
        """Open (creating parent dirs and the table if needed) the SQLite DB."""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS embeddings ("
            "chunk_id TEXT PRIMARY KEY, source_file TEXT, chunk_type TEXT, "
            "chapter_ref INTEGER, entity_refs TEXT, text TEXT, embedding BLOB)"
        )
        self._conn.commit()

    def upsert(
        self,
        chunk_id: str,
        source_file: str,
        chunk_type: str,
        chapter_ref: int | None,
        entity_refs: str,
        text: str,
        embedding: bytes,
    ) -> None:
        """Insert or replace the chunk identified by ``chunk_id``."""
        self._conn.execute(
            "INSERT OR REPLACE INTO embeddings "
            "(chunk_id, source_file, chunk_type, chapter_ref, entity_refs, text, embedding) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (chunk_id, source_file, chunk_type, chapter_ref, entity_refs, text, embedding),
        )
        self._conn.commit()

    def get(self, chunk_id: str) -> EmbeddingResult | None:
        """Return the chunk by id, or ``None`` if it is not stored."""
        row = self._conn.execute(
            "SELECT chunk_id, source_file, chunk_type, chapter_ref, "
            "entity_refs, text, embedding FROM embeddings WHERE chunk_id = ?",
            (chunk_id,),
        ).fetchone()
        return _row_to_result(row) if row else None

    def search_cosine(self, query_vec: bytes, top_k: int = 10) -> list[EmbeddingResult]:
        """Rank stored chunks by cosine similarity to ``query_vec``.

        ``query_vec`` is raw float32 bytes. Chunks whose embedding dimension
        differs from the query's are skipped (they are incomparable). Returns
        at most ``top_k`` results sorted by descending similarity.
        """
        import numpy as np

        query = np.frombuffer(query_vec, dtype=np.float32)  # type: ignore[var-annotated, unused-ignore]
        query_norm = float(np.linalg.norm(query))
        rows = self._conn.execute(
            "SELECT chunk_id, source_file, chunk_type, chapter_ref, "
            "entity_refs, text, embedding FROM embeddings"
        ).fetchall()
        results: list[EmbeddingResult] = []
        for row in rows:
            stored = np.frombuffer(row[6], dtype=np.float32)  # type: ignore[var-annotated, unused-ignore]
            if len(stored) != len(query):
                continue
            stored_norm = float(np.linalg.norm(stored))
            norm = query_norm * stored_norm
            sim = float(np.dot(query, stored)) / norm if norm > 0 else 0.0
            results.append(_row_to_result(row, similarity=sim))
        results.sort(key=lambda r: r.similarity, reverse=True)
        return results[:top_k]

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()


__all__ = [
    "CHUNK_TYPES",
    "EmbeddingResult",
    "EmbeddingStore",
    "embed_and_store",
    "get_shared_model",
    "is_embed_available",
]


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``pipeline-truth-embed``.

    Commands:
        rebuild --project-dir <dir>   Open/create the embedding DB (seed)
        update --project-dir <dir> --text <text>
            Embed a single text chunk and store it
    """
    import argparse
    import hashlib

    from shenbi.cli_utils import emit_json
    from shenbi.logging import configure_logging
    from shenbi.status import CommandStatus

    configure_logging()
    parser = argparse.ArgumentParser(prog="pipeline-truth-embed")
    parser.add_argument("command", choices=["rebuild", "update"])
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--text", default=None, help="Text to embed (for update)")
    args = parser.parse_args(argv)

    store = EmbeddingStore(Path(args.project_dir) / "truth-embeddings.db")

    if args.command == "update" and args.text:
        chunk_id = "manual-" + hashlib.md5(args.text.encode("utf-8")).hexdigest()[:12]
        ok = embed_and_store(store, args.text, chunk_id, "manual", "manual")
        store.close()
        emit_json(
            {"status": CommandStatus.OK if ok else CommandStatus.DEGRADED, "chunk_id": chunk_id}
        )
        return 0

    store.close()
    emit_json({"status": CommandStatus.OK, "command": args.command})
    return 0
