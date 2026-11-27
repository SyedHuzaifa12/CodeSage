"""Unit tests for conversation-history loading/fingerprinting (ADR-036)."""
from __future__ import annotations

import uuid

from app.ai.memory import history_fingerprint
from app.models.conversation import Conversation


def make_turn(question: str, answer: str, resolved: str | None = None) -> Conversation:
    return Conversation(id=uuid.uuid4(), repository_id=uuid.uuid4(), question=question, answer=answer, resolved_question=resolved)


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
