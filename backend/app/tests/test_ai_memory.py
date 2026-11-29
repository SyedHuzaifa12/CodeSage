"""Unit tests for conversation-history loading/fingerprinting (ADR-036)."""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio

from app.ai.memory import get_recent_turns, history_fingerprint, save_conversation_turn
from app.db.postgres import check_postgres_connection, get_session_factory
from app.models.conversation import Conversation
from app.models.repository import Repository


def make_turn(question: str, answer: str, resolved: str | None = None) -> Conversation:
    return Conversation(id=uuid.uuid4(), repository_id=uuid.uuid4(), question=question, answer=answer, resolved_question=resolved)


@pytest_asyncio.fixture
async def infra():
    if not await check_postgres_connection():
        pytest.skip("Postgres not reachable — skipping integration test.")
    yield


class TestHistoryFingerprint:
    def test_empty_history_has_empty_fingerprint(self) -> None:
        assert history_fingerprint([]) == ""

    def test_same_history_produces_same_fingerprint(self) -> None:
        turns = [make_turn("Q1", "A1")]
        assert history_fingerprint(turns) == history_fingerprint(turns)

    def test_different_history_produces_different_fingerprint(self) -> None:
        turns_a = [make_turn("Q1", "A1")]
        turns_b = [make_turn("Q2", "A2")]
        assert history_fingerprint(turns_a) != history_fingerprint(turns_b)

    def test_prefers_resolved_question_over_raw_question(self) -> None:
        turns_raw = [make_turn("what about the other one?", "A1", resolved="What model does X use?")]
        turns_literal = [make_turn("what about the other one?", "A1", resolved=None)]
        assert history_fingerprint(turns_raw) != history_fingerprint(turns_literal)

    def test_long_answer_is_truncated_before_hashing(self) -> None:
        """Bounded history: an arbitrarily long prior answer never makes the fingerprint (or rewrite prompt) unbounded."""
        short = [make_turn("Q", "A" * 300)]
        long_but_same_prefix = [make_turn("Q", "A" * 300 + "EXTRA TAIL CONTENT THAT SHOULD BE TRUNCATED AWAY" * 50)]
        # Both truncate to the same 300-char prefix of identical 'A's, so the fingerprints must match.
        assert history_fingerprint(short) == history_fingerprint(long_but_same_prefix)


@pytest.mark.asyncio
class TestGetRecentTurnsIsolation:
    """Live-DB regression for ADR-036's isolation guarantees (item 3 of the production audit).

    Each test builds its own throwaway repositories/conversations against
    the real Postgres the app connects to (skipped, not failed, when
    unreachable) — no mocking of the query itself, since the isolation
    guarantee is specifically about the real WHERE clause ``get_recent_turns``
    issues.
    """

    async def _make_repository(self, session) -> Repository:
        repository = Repository(
            id=uuid.uuid4(), name=f"history-isolation-test-{uuid.uuid4().hex[:8]}",
            local_path="/tmp/does-not-need-to-exist", status="ready", indexing_status="indexed",
        )
        session.add(repository)
        await session.flush()
        return repository

    async def test_repository_isolation_same_conversation_id_different_repo(self, infra) -> None:
        """A conversation_id reused (or guessed) against a different repository must never see the first repository's turns."""
        session_factory = get_session_factory()
        shared_conversation_id = uuid.uuid4()
        async with session_factory() as session:
            repo_a = await self._make_repository(session)
            repo_b = await self._make_repository(session)
            await save_conversation_turn(
                session, repository_id=repo_a.id, question="What does repo A do?", answer="Repo A answer",
                intent="general", verification_status="supported", total_latency_ms=10,
                conversation_id=shared_conversation_id,
            )
            await session.commit()

            turns_for_b = await get_recent_turns(session, repository_id=repo_b.id, conversation_id=shared_conversation_id)
            assert turns_for_b == []  # repo A's turn must never leak into repo B, even with the identical conversation_id

            turns_for_a = await get_recent_turns(session, repository_id=repo_a.id, conversation_id=shared_conversation_id)
            assert len(turns_for_a) == 1
            assert turns_for_a[0].question == "What does repo A do?"

    async def test_conversation_isolation_same_repository_different_conversation(self, infra) -> None:
        """Two different conversations about the SAME repository must never cross-contaminate."""
        session_factory = get_session_factory()
        async with session_factory() as session:
            repository = await self._make_repository(session)
            conv_1, conv_2 = uuid.uuid4(), uuid.uuid4()
            await save_conversation_turn(
                session, repository_id=repository.id, question="What LLM model does this use?",
                answer="gemini-2.5-flash", intent="general", verification_status="supported",
                total_latency_ms=10, conversation_id=conv_1,
            )
            await save_conversation_turn(
                session, repository_id=repository.id, question="What does the TicketService class do?",
                answer="It manages tickets.", intent="general", verification_status="supported",
                total_latency_ms=10, conversation_id=conv_2,
            )
            await session.commit()

            turns_1 = await get_recent_turns(session, repository_id=repository.id, conversation_id=conv_1)
            turns_2 = await get_recent_turns(session, repository_id=repository.id, conversation_id=conv_2)

            assert [t.question for t in turns_1] == ["What LLM model does this use?"]
            assert [t.question for t in turns_2] == ["What does the TicketService class do?"]

    async def test_unknown_conversation_id_returns_empty_not_an_error(self, infra) -> None:
        session_factory = get_session_factory()
        async with session_factory() as session:
            repository = await self._make_repository(session)
            await session.commit()
            turns = await get_recent_turns(session, repository_id=repository.id, conversation_id=uuid.uuid4())
            assert turns == []

    async def test_history_window_is_bounded_and_ordered_oldest_first(self, infra) -> None:
        session_factory = get_session_factory()
        async with session_factory() as session:
            repository = await self._make_repository(session)
            conversation_id = uuid.uuid4()
            for i in range(5):
                await save_conversation_turn(
                    session, repository_id=repository.id, question=f"Q{i}", answer=f"A{i}",
                    intent="general", verification_status="supported", total_latency_ms=10,
                    conversation_id=conversation_id,
                )
            await session.commit()

            turns = await get_recent_turns(session, repository_id=repository.id, conversation_id=conversation_id)
            assert len(turns) == 3  # MAX_HISTORY_TURNS, not all 5
            assert [t.question for t in turns] == ["Q2", "Q3", "Q4"]  # most recent 3, oldest first
