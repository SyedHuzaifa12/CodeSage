"""Persistent conversation history (CLAUDE.md §7).

Write path (every sprint since Sprint 5): each answered question is
logged to the already-existing ``conversations`` table (created in
Sprint 0B) for audit/analytics.

Read path (ADR-036, new): feeding a bounded window of a conversation's
own prior turns back into query resolution, so a follow-up question
("What about the other one?") can be rewritten into a standalone,
retrieval-ready question before intent classification/retrieval ever
runs. See ``app/ai/engine/history.py`` for the rewrite step itself —
this module only owns persistence/loading, never the rewrite logic.
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation

logger = logging.getLogger("codesage.ai.memory.conversation")

# Bounded history (ADR-036): a conversation's context never grows
# unboundedly — only the most recent turns are ever loaded or fed into
# a rewrite, regardless of how long the conversation has run.
MAX_HISTORY_TURNS = 3
# Each prior turn's answer is truncated to this many characters before
# being fed into the rewrite prompt — bounds the rewrite call's own
# token cost independent of how long any single past answer was.
_MAX_ANSWER_CHARS_IN_HISTORY = 300


async def save_conversation_turn(
    session: AsyncSession, *, repository_id: uuid.UUID, question: str, answer: str,
    intent: str, verification_status: str, total_latency_ms: int,
    conversation_id: Optional[uuid.UUID] = None, resolved_question: Optional[str] = None,
) -> Conversation:
    """Persist one question/answer turn.

    Best-effort from the caller's perspective: a failure here should
    never fail the overall ``/ask`` request (the answer has already
    been produced and verified) — see ``ai_service.py``'s call site,
    which wraps this in its own try/except.

    Args:
        session: The active database session.
        repository_id: The repository this turn was about.
        question: The user's raw query.
        answer: The final (possibly downgraded) answer text.
        intent: The classified intent, as its string value.
        verification_status: The verification gate's final status, as its string value.
        total_latency_ms: The full pipeline's total latency for this turn.
        conversation_id: Groups this turn with others in the same
            multi-turn conversation (ADR-036) — ``None`` for a caller
            that never supplied one (fully backward compatible: such a
            turn is simply never eligible to be loaded as history).
        resolved_question: The standalone, referent-resolved form of
            ``question`` actually used for retrieval, when it differs
            from the raw question (``None`` when no rewrite happened).

    Returns:
        The persisted conversation row.
    """
    conversation = Conversation(
        id=uuid.uuid4(), repository_id=repository_id, conversation_id=conversation_id,
        question=question, answer=answer, resolved_question=resolved_question,
        intent=intent, verification_status=verification_status, total_latency_ms=total_latency_ms,
    )
    session.add(conversation)
    await session.flush()
    return conversation


async def get_recent_turns(
    session: AsyncSession, *, repository_id: uuid.UUID, conversation_id: uuid.UUID, limit: int = MAX_HISTORY_TURNS,
) -> list[Conversation]:
    """Load the most recent turns of one specific conversation, oldest first.

    Isolation (ADR-036): both ``repository_id`` and ``conversation_id``
    are explicit ``WHERE`` clauses — a conversation's history can never
    leak into a different conversation (even one about the same
    repository) or a different repository (even if a ``conversation_id``
    were somehow guessed/reused, it is always paired with the
    repository being queried).

    Args:
        session: The active database session.
        repository_id: The repository this conversation is about.
        conversation_id: The conversation to load turns for.
        limit: Maximum number of most-recent turns to return (bounded
            history — see ``MAX_HISTORY_TURNS``).

    Returns:
        Up to ``limit`` most recent turns, ordered oldest-to-newest
        (the natural order for building a rewrite prompt) — empty if
        this is the conversation's first turn or the id is unknown.
    """
    stmt = (
        select(Conversation)
        .where(Conversation.repository_id == repository_id, Conversation.conversation_id == conversation_id)
        .order_by(Conversation.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    turns = list(result.scalars().all())
    turns.reverse()
    return turns


def history_fingerprint(turns: list[Conversation]) -> str:
    """A short, stable fingerprint of a history window's content.

    Used only to fold conversation context into the AI-answer cache key
    (see ``ai/cache.py``) when a follow-up's resolution actually depends
    on it — never computed from anything but the already-bounded
    ``turns`` list, so it can never make the cache key unbounded either.

    Args:
        turns: The turns ``get_recent_turns`` returned (oldest first).

    Returns:
        A digest of each turn's standalone question + truncated answer,
        joined in order; empty string for no history.
    """
    import hashlib

    if not turns:
        return ""
    pieces = [f"{t.resolved_question or t.question}|{(t.answer or '')[:_MAX_ANSWER_CHARS_IN_HISTORY]}" for t in turns]
    return hashlib.sha256("\n".join(pieces).encode("utf-8")).hexdigest()[:16]
