"""Unit tests for conversation-history resolution (ADR-036): the follow-up heuristic and rewrite step.

No database, no real LLM call (spec §17) — ``resolve_followup_query``'s
provider call is monkeypatched.
"""
from __future__ import annotations

import uuid

import pytest

import app.ai.engine.history as history
from app.ai.engine.history import looks_like_followup, resolve_followup_query
from app.ai.llm.provider import LLMCompletion
from app.core.config import Settings
from app.models.conversation import Conversation
from app.retrieval.utils import analyze_query


def make_turn(question: str, answer: str, resolved: str | None = None) -> Conversation:
    return Conversation(
        id=uuid.uuid4(), repository_id=uuid.uuid4(), conversation_id=uuid.uuid4(),
        question=question, answer=answer, resolved_question=resolved,
    )


class TestLooksLikeFollowup:
    def test_short_referent_query_is_a_followup(self) -> None:
        assert looks_like_followup(analyze_query("What about the other one?")) is True

    def test_short_input_guardrail_followup(self) -> None:
        assert looks_like_followup(analyze_query("And what about the input guardrails?")) is True

    def test_which_methods_followup(self) -> None:
        assert looks_like_followup(analyze_query("Which of its methods would I call to mark one as resolved?")) is True

    def test_standalone_question_is_not_a_followup(self) -> None:
        assert looks_like_followup(analyze_query("What does this repository do?")) is False

    def test_longer_standalone_question_with_a_pronoun_is_not_flagged_if_it_has_enough_content(self) -> None:
        analysis = analyze_query(
            "Does this repository implement a GraphQL API with subscriptions and rate limiting using Redis?"
        )
        assert looks_like_followup(analysis) is False

    def test_blank_query_is_not_a_followup(self) -> None:
        assert looks_like_followup(analyze_query("   ")) is False

    def test_topic_change_question_is_not_a_followup(self) -> None:
        """A genuinely new topic, even if short, must not be mistaken for a follow-up."""
        assert looks_like_followup(analyze_query("What LLM model does this agent use?")) is False


class TestResolveFollowupQuery:
    async def test_no_history_returns_none(self) -> None:
        result = await resolve_followup_query(llm_settings=Settings().llm, query="what about the other one?", turns=[])
        assert result is None

    async def test_successful_rewrite_is_returned(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def fake_complete_with_retry(provider, system_prompt, user_prompt, settings):
            return LLMCompletion(text="What LLM model does the academic_websearch_agent use?", provider="fake", model="fake")

        monkeypatch.setattr(history, "get_llm_provider", lambda: object())
        monkeypatch.setattr(history, "complete_with_retry", fake_complete_with_retry)

        turns = [make_turn("What LLM model does the academic_newresearch agent use?", "It uses MODEL, undefined in the repo.")]
        result = await resolve_followup_query(llm_settings=Settings().llm, query="What about the other one?", turns=turns)
        assert result == "What LLM model does the academic_websearch_agent use?"

    async def test_provider_failure_fails_open_to_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def fake_complete_with_retry(*args, **kwargs):
            raise RuntimeError("provider down")

        monkeypatch.setattr(history, "get_llm_provider", lambda: object())
        monkeypatch.setattr(history, "complete_with_retry", fake_complete_with_retry)

        turns = [make_turn("Q", "A")]
        result = await resolve_followup_query(llm_settings=Settings().llm, query="what about the other one?", turns=turns)
        assert result is None

    async def test_empty_completion_fails_open_to_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def fake_complete_with_retry(provider, system_prompt, user_prompt, settings):
            return LLMCompletion(text="   ", provider="fake", model="fake")

        monkeypatch.setattr(history, "get_llm_provider", lambda: object())
        monkeypatch.setattr(history, "complete_with_retry", fake_complete_with_retry)

        turns = [make_turn("Q", "A")]
        result = await resolve_followup_query(llm_settings=Settings().llm, query="what about it?", turns=turns)
        assert result is None
