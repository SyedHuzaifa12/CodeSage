"""AI Engine service — the DI entry point ``ai/api.py`` depends on.

Mirrors ``RetrievalService``/``KnowledgeService`` exactly: constructor
takes ``session``+``settings``, one public async method does the work.
Owns everything that wraps the pipeline itself (cache lookup/write,
repository validation, the hard total-timeout, conversation
persistence, exception mapping) — never the pipeline's internal logic,
which lives entirely in ``ai/engine/orchestrator.py``.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.cache import build_cache_key, get_ai_corpus_version, get_cached_answer, set_cached_answer
from app.ai.engine.history import looks_like_followup
from app.ai.engine.orchestrator import run_pipeline
from app.ai.exceptions import AIError, LLMProviderError, LLMTimeoutError, RepositoryNotReadyForAIError
from app.ai.graph.state import AIGraphState
from app.ai.memory import get_recent_turns, history_fingerprint, save_conversation_turn
from app.ai.schemas.dto import AskResponseData
from app.core.config import Settings
from app.db.redis import get_redis_client
from app.knowledge import repository as knowledge_db
from app.repository import repository as repository_db
from app.repository.exceptions import RepositoryNotFoundError
from app.retrieval.utils import analyze_query

logger = logging.getLogger("codesage.ai.services.ai_service")


class AIOrchestratorService:
    """Runs the AI Engine pipeline for a single question against one repository."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        """Initialize the service.

        Args:
            session: The request-scoped database session.
            settings: Application settings (AI/LLM/retrieval config live here).
        """
        self._session = session
        self._settings = settings

    async def ask(
        self, repository_id: uuid.UUID, query: str, *, top_k: Optional[int] = None,
        sources: Optional[list[str]] = None, force_refresh: bool = False,
        conversation_id: Optional[uuid.UUID] = None,
    ) -> AskResponseData:
        """Answer one repository question, grounded in retrieved evidence.

        Args:
            repository_id: The repository to answer about — every
                stage is scoped to this id; no cross-repository leakage
                is possible (validated up front, and baked into the
                cache key).
            query: The user's free-text question.
            top_k: Optional retrieval top-K override.
            sources: Optional retrieval sources override.
            force_refresh: Bypass the AI answer cache for this request.
            conversation_id: Groups this question with prior turns in
                the same conversation (ADR-036). ``None`` on a
                conversation's first turn — one is generated and
                returned so the caller can pass it on the next turn;
                every request is otherwise answered exactly as before
                (fully backward compatible).

        Returns:
            The grounded, cited, verified answer.

        Raises:
            RepositoryNotFoundError: If no repository has that id.
            RepositoryNotReadyForAIError: If the repository hasn't finished knowledge-indexing yet.
            LLMTimeoutError: If the whole pipeline exceeds its total timeout budget.
        """
        cfg = self._settings.ai
        request_id = str(uuid.uuid4())
        total_started = time.perf_counter()

        repository = await repository_db.get_by_id(self._session, repository_id)
        if repository is None:
            raise RepositoryNotFoundError(f"Repository '{repository_id}' was not found.")

        knowledge_state = await knowledge_db.get_index_state(self._session, repository_id)
        if knowledge_state is None or knowledge_state.status != "ready":
            raise RepositoryNotReadyForAIError(
                f"Repository '{repository_id}' has not finished knowledge-indexing yet — run indexing first."
            )

        # ADR-036. A fresh conversation gets a new id up front (even on a
        # cache hit) so the response always carries one back to the
        # caller. History is only ever loaded scoped to BOTH this
        # repository and this exact conversation id (see
        # ``get_recent_turns``'s isolation guarantee) — a brand-new id
        # naturally loads zero turns, identical to pre-ADR-036 behavior.
        effective_conversation_id = conversation_id or uuid.uuid4()
        analysis = analyze_query(query)
        history_turns: list = []
        is_followup = bool(conversation_id) and looks_like_followup(analysis)
        if is_followup:
            history_turns = await get_recent_turns(
                self._session, repository_id=repository_id, conversation_id=conversation_id,
            )

        redis_client = get_redis_client() if cfg.answer_cache_enabled else None
        cache_key: Optional[str] = None

        if redis_client is not None and analysis.normalized:
            # The key is computed (and, below, written to) regardless of
            # force_refresh — only the *lookup* is skipped for a forced
            # refresh. Gating key computation itself on force_refresh
            # would mean a forced-refresh call never populates the
            # cache, so every subsequent normal call would incorrectly
            # miss forever.
            corpus_version = await get_ai_corpus_version(self._session, repository_id)
            # Conversation context only enters the cache key when it can
            # actually affect the answer (a follow-up with real history
            # to resolve against) — every other request's key is
            # byte-identical to pre-ADR-036 behavior, so the dominant
            # case (first-turn/standalone questions) keeps sharing cache
            # entries exactly as before. When it DOES apply, both the
            # conversation id and a fingerprint of the specific history
            # window are folded in: two different conversations (or the
            # same conversation at two different points) asking the
            # identical ambiguous fragment ("what about the other one?")
            # must never collide.
            conversation_cache_component = (
                f"{effective_conversation_id}:{history_fingerprint(history_turns)}" if is_followup else None
            )
            cache_key = build_cache_key(
                repository_id=repository_id, normalized_query=analysis.normalized, top_k=top_k, sources=sources,
                corpus_version=corpus_version, llm_settings=self._settings.llm,
                conversation_component=conversation_cache_component,
            )
            if not force_refresh:
                cached = await get_cached_answer(redis_client, cache_key)
                if cached is not None:
                    cached.metadata.cache_hit = True
                    cached.metadata.stage_latency_ms.total_ms = int((time.perf_counter() - total_started) * 1000)
                    cached.conversation_id = effective_conversation_id
                    logger.info("AI cache hit for repository %s (request %s)", repository_id, request_id)
                    return cached

        initial_state: AIGraphState = {
            "request_id": request_id, "repository_id": repository_id, "repository": repository, "query": query,
            "top_k_override": top_k, "sources_override": sources, "session": self._session, "settings": self._settings,
            "retry_count": 0, "force_insufficient": False, "stage_latency_ms": {},
            "conversation_id": effective_conversation_id, "history_turns": history_turns, "resolved_query": None,
        }

        try:
            final_state = await asyncio.wait_for(run_pipeline(initial_state), timeout=cfg.total_timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise LLMTimeoutError(f"The AI pipeline exceeded its total timeout budget ({cfg.total_timeout_seconds}s).") from exc
        except (LLMProviderError, LLMTimeoutError):
            raise
        except Exception as exc:  # noqa: BLE001 -- any unexpected internal failure must not leak as a raw 500
            logger.exception("AI pipeline crashed for repository %s (request %s)", repository_id, request_id)
            raise AIError(f"The AI pipeline failed unexpectedly: {exc}") from exc

        response: AskResponseData = final_state["final_response"]
        logger.info(
            "AI answer for repository %s (request %s): intent=%s verification=%s retries=%d total_ms=%d",
            repository_id, request_id, response.metadata.intent, response.verification.status,
            response.metadata.retry_count, response.metadata.stage_latency_ms.total_ms,
        )

        if redis_client is not None and cache_key is not None:
            await set_cached_answer(redis_client, cache_key, response, cfg.answer_cache_ttl_seconds)

        try:
            await save_conversation_turn(
                self._session, repository_id=repository_id, question=query, answer=response.answer,
                intent=response.metadata.intent, verification_status=response.verification.status,
                total_latency_ms=response.metadata.stage_latency_ms.total_ms,
                conversation_id=effective_conversation_id, resolved_question=response.resolved_query,
            )
        except Exception:  # noqa: BLE001 -- persisting history must never fail an already-produced answer
            logger.warning("Failed to persist conversation turn for repository %s (non-fatal)", repository_id, exc_info=True)

        return response
