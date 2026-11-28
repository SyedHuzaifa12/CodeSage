"""Unit tests for the response formatter's presentation-only behavior (ASKAI_RESPONSE_UX_AUDIT / ADR-038).

Covers only the formatting layer: text cleanup must never touch the
evidence/citation list, and the two fixed downgrade messages must stay
exactly as they were (no softening of an honest non-answer).
"""
from __future__ import annotations

import uuid

from app.ai.engine.formatter import _clean_markdown_artifacts, format_response
from app.ai.graph.state import EvidenceWithText, LLMAnswer
from app.ai.schemas.intent import QueryIntent
from app.ai.schemas.verification import VerificationResult, VerificationStatus

REPO_ID = uuid.uuid4()


def make_evidence(file_path: str = "a/b.py", symbol_name: str | None = "foo") -> EvidenceWithText:
    return EvidenceWithText(
        file_path=file_path, symbol_name=symbol_name, symbol_type="function" if symbol_name else None,
        start_line=1, end_line=10, retrieval_score=0.9, retrieval_sources=["semantic"],
        text="def foo(): pass",
    )


def make_llm_answer(text: str) -> LLMAnswer:
    return LLMAnswer(text=text, provider="groq", model="openai/gpt-oss-120b", prompt_tokens=10, completion_tokens=20)


class TestCleanMarkdownArtifacts:
    def test_strips_trailing_hard_break_whitespace(self) -> None:
        assert _clean_markdown_artifacts("line one  \nline two\t\n") == "line one\nline two"

    def test_collapses_blank_line_runs_but_keeps_paragraph_breaks(self) -> None:
        text = "Para one.\n\n\n\n\nPara two."
        assert _clean_markdown_artifacts(text) == "Para one.\n\nPara two."

    def test_empty_string_is_a_noop(self) -> None:
        assert _clean_markdown_artifacts("") == ""

    def test_does_not_touch_real_content(self) -> None:
        text = "The `foo()` function in `a/b.py` returns `None`."
        assert _clean_markdown_artifacts(text) == text


class TestFormatResponseNeverAltersEvidence:
    """The cleanup must only ever change `answer`, never `evidence`/citations — the guardrail this whole
    task is built around (presentation != retrieval/evidence)."""

    def _call(self, status: VerificationStatus, answer_text: str = "See `a/b.py`.  \n\n\n\nMore text.") -> tuple:
        evidence = [make_evidence()]
        response = format_response(
            repository_id=REPO_ID, query="q", intent=QueryIntent.GENERAL,
            llm_answer=make_llm_answer(answer_text), evidence=evidence,
            verification=VerificationResult(status=status, reasons=["ok"]),
            retry_count=0, cache_hit=False, stage_latency_ms={"llm": 100}, retrieval_candidates=5,
        )
        return response, evidence

    def test_supported_answer_is_cleaned_but_evidence_untouched(self) -> None:
        response, evidence = self._call(VerificationStatus.SUPPORTED)
        assert response.answer == "See `a/b.py`.\n\nMore text."
        assert len(response.evidence) == 1
        assert response.evidence[0].file_path == evidence[0]["file_path"]
        assert response.evidence[0].symbol_name == evidence[0]["symbol_name"]
        assert response.relevant_files == ["a/b.py"]
        assert response.relevant_symbols == ["foo"]

    def test_partially_supported_answer_is_cleaned_too(self) -> None:
        response, _ = self._call(VerificationStatus.PARTIALLY_SUPPORTED)
        assert "\n\n\n" not in response.answer

    def test_contradicted_uses_fixed_message_verbatim_not_cleaned_llm_text(self) -> None:
        response, evidence = self._call(VerificationStatus.CONTRADICTED, answer_text="garbage  \n\n\n\nmore garbage")
        assert response.answer == (
            "I could not produce a reliably grounded answer to this question — my draft answer referenced "
            "information that doesn't match the retrieved repository evidence. Please try rephrasing the question "
            "or asking about a more specific file, symbol, or module."
        )
        # Citations still surface even on a downgraded answer (existing, unchanged behavior).
        assert len(response.evidence) == 1
        assert response.evidence[0].file_path == evidence[0]["file_path"]

    def test_insufficient_evidence_with_no_llm_text_uses_fixed_message(self) -> None:
        response = format_response(
            repository_id=REPO_ID, query="q", intent=QueryIntent.GENERAL, llm_answer=None, evidence=[],
            verification=VerificationResult(status=VerificationStatus.INSUFFICIENT_EVIDENCE, reasons=["no evidence"]),
            retry_count=0, cache_hit=False, stage_latency_ms={}, retrieval_candidates=0,
        )
        assert response.answer == "I don't have enough repository evidence to answer this question with confidence."
        assert response.evidence == []
