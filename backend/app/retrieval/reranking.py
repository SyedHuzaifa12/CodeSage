"""Cross-encoder reranking — pre-Sprint-5 hardening pass.

Fusion (Sprint 4) only ever sees proxy signals: cosine similarity,
trigram similarity, relationship-type weight. None of them actually
read "does this text answer the query" — a cross-encoder does, scoring
the literal (query, candidate text) pair. Applied only to the fusion
stage's top candidate pool (bounded, configurable) — cross-encoders
cost one forward pass per candidate, so reranking the full candidate
set would defeat the sprint's latency requirements for no added value
(candidates ranked far outside the pool are already known-irrelevant).

Kept behind the same provider-interface pattern as
``knowledge/embedding.py`` so a future model swap or hosted reranking
API touches only this file.
"""
from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import RetrievalSettings, get_settings
from app.models.repository import Repository
from app.repository.utils import resolve_repository_file_path
from app.retrieval.candidates import Candidate
from app.retrieval.repository import get_chunk_content_by_exact_id, get_chunk_content_by_overlap

logger = logging.getLogger("codesage.retrieval.reranking")


class RerankProvider(Protocol):
    """Interface every reranking backend must implement."""

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Score each document's relevance to the query.

        Args:
            query: The user's query text.
            documents: Candidate document texts, in order.

        Returns:
            One relevance score per document, same order — higher is
            more relevant. Not bounded to any fixed range (raw
            cross-encoder logits); only relative order/magnitude
            within one call is meaningful.
        """
        ...


class CrossEncoderRerankProvider:
    """Local, offline reranker backed by ``fastembed``'s ONNX cross-encoder.

    Same library already in the stack for embeddings (Sprint 3) — no
    new dependency. ``ms-marco-MiniLM-L-6-v2`` is a small (~80MB),
    widely-used, CPU-fast reranking model.
    """

    def __init__(self, settings: RetrievalSettings) -> None:
        """Load the configured cross-encoder model.

        Args:
            settings: The active retrieval settings.
        """
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        from app.core.config import get_settings as _get_settings

        cache_dir = _get_settings().llm.embedding_model_cache_dir
        load_started = time.perf_counter()
        self._model = TextCrossEncoder(model_name=settings.reranking_model, cache_dir=cache_dir)
        logger.info(
            "Loaded reranking model '%s' in %dms", settings.reranking_model,
            int((time.perf_counter() - load_started) * 1000),
        )

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Score each document's relevance to the query.

        Args:
            query: The user's query text.
            documents: Candidate document texts, in order.

        Returns:
            One relevance score per document, same order.
        """
        if not documents:
            return []
        return [float(score) for score in self._model.rerank(query, documents)]


@lru_cache
def get_rerank_provider() -> RerankProvider:
    """Return the process-wide cached reranking provider.

    Mirrors ``knowledge/embedding.py::get_embedding_provider``'s
    no-argument, settings-read-inside pattern (``RetrievalSettings`` is
    a mutable Pydantic model and therefore not hashable).

    Returns:
        A ready-to-use reranking provider.
    """
    return CrossEncoderRerankProvider(get_settings().retrieval)


def read_candidate_text(repository: Repository, candidate: Candidate, max_chars: int = 4000) -> str | None:
    """Re-read a candidate's exact source lines from the repository's local clone.

    DISK-ONLY fallback — prefer ``read_candidate_text_async`` (ADR-040),
    which tries the persisted ``KnowledgeChunk.content`` first and only
    falls back to this function when nothing was ever persisted (chunks
    created before ADR-032, or whose content exceeded the persistence
    cap). Kept as its own function because it needs no DB session and
    is still exercised directly by existing tests/callers that only
    have a ``Repository`` object in hand.

    In the hosted deployment (``render.yaml``, ADR-028/030), the
    ``codesage-api`` service that answers questions and the
    ``codesage-indexer`` service that clones/indexes a repository are
    two separate processes with separate, ephemeral disks — the API
    service never has the clone this function needs, so it always
    returns ``None`` there. This is the reason ``read_candidate_text_async``
    exists at all: it is the only one of these two functions that works
    in that deployment topology.

    Args:
        repository: The owning repository (for its local clone path).
        candidate: The candidate to read text for.
        max_chars: Safety cap in case of a pathological line range.

    Returns:
        The candidate's source text, or ``None`` if it can no longer be
        read (file deleted/renamed/binary since indexing, or the local
        clone this process needs simply isn't on this disk) — the
        caller must treat this as "skip reranking for this one
        candidate", not a fatal error.
    """
    if candidate.start_line is None or candidate.end_line is None:
        return None
    absolute_path = resolve_repository_file_path(repository.local_path, candidate.file_path)
    if absolute_path is None:
        return None
    try:
        lines = absolute_path.read_text(encoding="utf-8").splitlines()
        text = "\n".join(lines[candidate.start_line - 1 : candidate.end_line])
        return text[:max_chars] if text.strip() else None
    except (OSError, UnicodeDecodeError):
        return None


async def read_candidate_text_async(
    session: AsyncSession | None, repository: Repository, candidate: Candidate, max_chars: int = 4000
) -> str | None:
    """Read a candidate's source text, preferring the database over the local disk clone (ADR-040).

    Tries, in order:
      1. An exact ``KnowledgeChunk.content`` lookup by the candidate's
         own ``chunk_id`` (set for semantic and chunk-content-lexical
         candidates — the common case, and an exact match since the
         candidate's line range *is* that chunk's line range).
      2. A best-overlapping chunk for the same file (for a symbol/file
         lexical candidate, which carries only the symbol's own line
         range, not a chunk id).
      3. ``read_candidate_text`` (disk), only if neither DB lookup found
         anything — covers chunks created before ADR-032 or whose text
         exceeded the persistence cap; this is also what makes local
         development (where the clone is always on disk) behave exactly
         as before for any content the DB doesn't have.

    This function is what actually fixes evidence/context construction
    in the hosted deployment (``render.yaml``): the DB (Postgres via
    Neon) is shared and always reachable from both services, unlike the
    local disk, which is not.

    Args:
        session: The active database session, or ``None`` to skip the
            DB lookups and go straight to the disk fallback (used only
            by tests that construct a service without a real session —
            production code always has a real one).
        repository: The owning repository (for its id and, if needed,
            its local clone path for the disk fallback).
        candidate: The candidate to read text for.
        max_chars: Safety cap in case of a pathological line range.

    Returns:
        The candidate's source text, or ``None`` if it could not be
        found anywhere (DB or disk).
    """
    if session is not None:
        if candidate.chunk_id is not None:
            content = await get_chunk_content_by_exact_id(session, repository.id, candidate.chunk_id)
            if content:
                return content[:max_chars]
        if candidate.start_line is not None and candidate.end_line is not None:
            content = await get_chunk_content_by_overlap(
                session, repository.id, candidate.file_id, candidate.start_line, candidate.end_line
            )
            if content:
                return content[:max_chars]
    return read_candidate_text(repository, candidate, max_chars=max_chars)
