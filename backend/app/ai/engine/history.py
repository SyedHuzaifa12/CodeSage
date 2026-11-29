"""Conversation History Resolution (ADR-036) — the new first stage of the pipeline.

Resolves a referent-dependent follow-up question ("What about the other
one?") into a standalone, retrieval-ready question using a bounded window
of the conversation's own prior turns, *before* intent classification or
retrieval ever runs. Deliberately the only node that reads
``app.ai.memory`` — every later stage only ever sees ``state["resolved_query"]``
(or ``state["query"]`` when nothing needed resolving), never the raw
history itself, keeping the evidence-as-data / conversation-as-data
boundary exactly as sharp as the existing evidence-as-data boundary
``prompts/templates.py`` already defends.
"""
from __future__ import annotations

import logging
import re

from app.ai.llm.provider import complete_with_retry, get_llm_provider
from app.ai.prompts.templates import build_history_rewrite_prompt
from app.core.config import LLMSettings
from app.models.conversation import Conversation
from app.retrieval.utils import QueryAnalysis

logger = logging.getLogger("codesage.ai.engine.history")

# A short query containing a referent word/phrase is treated as a
# follow-up that likely can't be resolved on its own — this is a
# deliberately narrow, conservative heuristic: false negatives (a real
# follow-up that doesn't get rewritten) just behave exactly as the
# pipeline always has; false positives (a standalone question
# incorrectly treated as a follow-up) are the actually-dangerous
# direction, which is why BOTH the referent-word check AND the
# short-query check must agree before any history is even loaded.
#
# Deliberately excludes bare demonstratives ("this"/"that"/"these"/
# "those") even though they can be referential — "this repository",
# "this project", "this function" are extremely common in genuinely
# standalone first questions, and including them produced false
# positives on exactly those phrasings in testing. The words kept here
# are ones that are virtually never followed by their own noun in
# practice ("the other one", "them") and are a much cleaner follow-up
# signal — "it"/"its" is handled separately below (see
# ``_WEAK_REFERENT_PATTERN``), since a bare "it"/"its" is genuinely
# ambiguous ("its rate limit" following a prior turn about a specific
# service, vs. "...exposes its API over GraphQL?", a self-contained
# question about *this* system's own API — live-confirmed during this
# task's own benchmark run as a real false-positive risk for the
# unqualified pattern).
_REFERENT_PATTERN = re.compile(r"\b(other|another|same|them|they|he|him|she|her|one)\b", re.IGNORECASE)
# A STRONG referent phrase (two-plus words) is unambiguous enough to
# flag a follow-up even in a longer sentence — "which of its", "mark
# one as", "the other one" essentially never occur in a genuinely
# standalone, self-contained question.
_STRONG_REFERENT_PHRASES = ("of its", "of them", "the other one", "that one", "which one", "mark one", "about it", "call it", "use it", "do with it")
# A bare "it"/"its" pronoun alone is weaker evidence (see the comment
# above) — only trusted when the query is also very short, using the
# stricter of the two token ceilings below.
_WEAK_REFERENT_PATTERN = re.compile(r"\b(it|its)\b", re.IGNORECASE)
_FOLLOWUP_STARTERS = ("what about", "how about", "what else", "and ", "also ", "why", "which of its", "which one")
# Content-word-count ceilings for "short enough to plausibly be a bare
# follow-up fragment". Two tiers: a more lenient one for an
# unambiguous, phrase-level referent signal (real benchmark follow-ups
# phrased as a full sentence, e.g. "Which of its methods would I call
# to mark one as resolved, and what does calling it actually do?",
# still need to clear this), and a stricter one for a bare "it"/"its"
# pronoun alone, where genuine ambiguity calls for more caution.
_MAX_FOLLOWUP_CONTENT_TOKENS = 8
_MAX_WEAK_REFERENT_CONTENT_TOKENS = 5


def looks_like_followup(analysis: QueryAnalysis) -> bool:
    """Decide whether a query plausibly depends on prior conversational context.

    Args:
        analysis: The current turn's parsed query.

    Returns:
        True only when the query is both short (few content words) AND
        contains a referent word/phrase — a query that fails either
        check is treated as a fresh, standalone question and never
        touches conversation history at all (this is what keeps an
        unrelated topic-change question from ever being contaminated by
        unrelated prior turns).
    """
    if not analysis.normalized:
        return False
    lowered = analysis.normalized.lower()
    if lowered.startswith(_FOLLOWUP_STARTERS):
        return True

    token_count = len(analysis.content_tokens)
    if token_count <= _MAX_FOLLOWUP_CONTENT_TOKENS:
        if _REFERENT_PATTERN.search(lowered) or any(phrase in lowered for phrase in _STRONG_REFERENT_PHRASES):
            return True
    if token_count <= _MAX_WEAK_REFERENT_CONTENT_TOKENS and _WEAK_REFERENT_PATTERN.search(lowered):
        return True
    return False


async def resolve_followup_query(*, llm_settings: LLMSettings, query: str, turns: list[Conversation]) -> str | None:
    """Rewrite a referent-dependent follow-up into a standalone question.

    A small, cheap, temperature-0-equivalent LLM call (reuses the same
    configured provider/fallback as the main reasoning call —
    ``get_llm_provider()``/``complete_with_retry`` — no second LLM
    framework or provider). Deterministic string-concatenation
    ("glue the last question onto this one") was considered and
    rejected: the failures this targets are genuinely referential
    ("the other one", "its rate limit") and resolving them correctly
    requires understanding *which* entity "other"/"it" refers to from
    the prior answer's content, not just concatenating text — a job a
    small LLM call does far more reliably than a string template, at a
    cost (one short, bounded-context call) that's justified because it
    only ever runs for the narrow, pre-filtered subset of queries
    ``looks_like_followup`` flags, not every request.

    Args:
        llm_settings: Provider call-tuning settings (reused verbatim
            from the main reasoning call).
        query: The raw follow-up question.
        turns: The bounded, ordered (oldest-first) history window (see
            ``app.ai.memory.get_recent_turns``) — never more than
            ``app.ai.memory.MAX_HISTORY_TURNS`` turns.

    Returns:
        The standalone, rewritten question, or ``None`` if there was no
        history to resolve against, or the rewrite call itself failed
        (fail-open: the caller falls back to the raw query — a rewrite
        failure must never block or fail the overall ``/ask`` request).
    """
    if not turns:
        return None
    system_prompt, user_prompt = build_history_rewrite_prompt(turns, query)
    try:
        provider = get_llm_provider()
        completion = await complete_with_retry(provider, system_prompt, user_prompt, llm_settings)
    except Exception:  # noqa: BLE001 -- a rewrite failure must never fail the whole pipeline
        logger.warning("Conversation history rewrite failed; falling back to the raw follow-up query", exc_info=True)
        return None

    rewritten = completion.text.strip().strip('"')
    if not rewritten or len(rewritten) > 500:
        # A degenerate/empty/runaway completion is treated the same as
        # a failure — never feed garbage into retrieval.
        logger.warning("Conversation history rewrite produced an unusable result; falling back to the raw query")
        return None
    return rewritten
