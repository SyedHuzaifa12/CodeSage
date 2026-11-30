"""Evidence Selection + Context Construction (spec §4/§5).

Two distinct concerns kept in one file (matching the pre-existing
``ai/engine/`` skeleton's file layout, which has no separate file for
each): ``select_evidence`` decides *which* retrieval results are worth
using; ``build_context`` turns the selected ones into the deterministic
text block sent to the LLM. Neither function ever aims for "as much
evidence as possible" — both are budget-bounded by ``AISettings``.
"""
from __future__ import annotations

import logging
from typing import Optional

import json
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.graph.state import EvidenceWithText
from app.ai.schemas.intent import QueryIntent
from app.core.config import AISettings
from app.models.repository import Repository
from app.models.repository_intelligence import RepositoryIntelligence
from app.retrieval.reranking import read_candidate_text_async
from app.retrieval.repository import get_file_content_by_path
from app.retrieval.schemas import EvidenceResult

logger = logging.getLogger("codesage.ai.engine.context")

# ADR-042. A question about "how does X work" can genuinely be asking about functionality this
# repository doesn't implement itself at all -- it delegates to an external dependency (e.g. modern
# Express's own routing internals live in the separate "router" npm package, not lib/router/, which
# simply doesn't exist in that repository's own source). Without knowing the declared dependency
# list, the model has no way to distinguish "we failed to find this" from "this genuinely isn't part
# of this repository" and can only ever say the former -- correct in spirit (never fabricate), but
# needlessly vague versus the precise, more satisfying answer this list makes possible.
_DEPENDENCY_MANIFEST_PATHS = ("package.json", "requirements.txt")
_MAX_DEPENDENCIES_LISTED = 40  # a small, fixed context-budget cost regardless of how large the manifest is


def _parse_declared_dependencies(path: str, content: str) -> list[str]:
    """Extract a flat list of declared external dependency names from one manifest file's text.

    Deliberately permissive: a manifest this small being slightly malformed (a stray trailing
    comma some parsers tolerate, an unexpected encoding) should degrade to "no dependency context
    this turn", never raise and break context construction for an otherwise-normal question.

    Args:
        path: Which of ``_DEPENDENCY_MANIFEST_PATHS`` this content came from (selects the format).
        content: The manifest file's raw persisted text.

    Returns:
        Declared dependency names, deduplicated, in file order. Empty if the file couldn't be
        parsed in the expected shape for its path.
    """
    try:
        if path == "package.json":
            data = json.loads(content)
            names: list[str] = []
            for section in ("dependencies", "devDependencies"):
                names.extend(data.get(section, {}).keys())
            return list(dict.fromkeys(names))  # de-dup, preserve first-seen order
        if path == "requirements.txt":
            names = []
            for line in content.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line or line.startswith("-"):
                    continue
                match = re.match(r"^[A-Za-z0-9_.-]+", line)
                if match:
                    names.append(match.group(0))
            return list(dict.fromkeys(names))
    except (json.JSONDecodeError, AttributeError, TypeError):
        pass
    return []


async def _build_dependency_context_block(session: AsyncSession | None, repository: Repository) -> Optional[str]:
    """Build the small "declared external dependencies" context block, if a manifest is indexed (ADR-042).

    Args:
        session: The active database session, or ``None`` to skip the lookup entirely (used only by
            tests that construct the pipeline without a real session — production code always has one).
        repository: The repository being asked about.

    Returns:
        A short, capped context block naming the repository's own declared dependencies, or
        ``None`` if no recognized manifest file was found/parseable — the caller must treat this
        as "say nothing", not an error.
    """
    if session is None:
        return None
    for path in _DEPENDENCY_MANIFEST_PATHS:
        content = await get_file_content_by_path(session, repository.id, path)
        if not content:
            continue
        names = _parse_declared_dependencies(path, content)
        if not names:
            continue
        shown = names[:_MAX_DEPENDENCIES_LISTED]
        suffix = f", and {len(names) - len(shown)} more" if len(names) > len(shown) else ""
        return (
            "[External Dependencies] This repository declares these external dependencies in "
            f"{path} (their own implementation is NOT part of this repository's source and is never "
            f"available as evidence — if asked about functionality one of these provides, say so by name "
            f"instead of a generic insufficient-evidence answer): {', '.join(shown)}{suffix}."
        )
    return None

# IMPLEMENTATION questions benefit from depth (multiple pieces of one
# file's logic); every other intent benefits more from breadth across
# files — a deliberately small, named exception rather than a tunable
# per-intent table (keeps the diversity rule easy to reason about).
_IMPLEMENTATION_EXTRA_PER_FILE = 2

_PER_ITEM_CHAR_CAP = 2_500  # a single oversized chunk must never consume the whole context budget

# ADR-035. A candidate spanning fewer lines than this is treated as
# likely-boilerplate (an import line, a decorator, a bare declaration
# like ``const router = express.Router();``) for the purpose of the
# per-file diversity cap below — never for exclusion outright, and
# never overriding a file's single best-ranked match (see
# ``select_evidence``). Line span, not character count, is used because
# it's already present on every ``EvidenceResult`` at selection time;
# reading the real source text this early would mean every candidate
# pays the on-disk read cost ``build_context`` already pays later only
# for the ones actually selected.
_MIN_INFORMATIVE_LINES = 3


def _line_span(item: EvidenceResult) -> int:
    """How many lines a candidate covers — a free, already-available informativeness proxy.

    Args:
        item: One retrieval result.

    Returns:
        The inclusive line count, or a value at the "informative"
        threshold if the candidate carries no line range at all (e.g. a
        whole-repository structural/summary item) — such an item is
        never penalized for lacking a range it was never going to have.
    """
    if item.start_line is None or item.end_line is None:
        return _MIN_INFORMATIVE_LINES
    return item.end_line - item.start_line + 1


def select_evidence(results: list[EvidenceResult], intent: QueryIntent, cfg: AISettings) -> list[EvidenceResult]:
    """Pick the smallest sufficient set of high-quality evidence from already-ranked results.

    Retrieval has already ranked and deduplicated ``results`` — this
    applies two further, LLM-context-specific constraints: a per-file
    diversity cap (so a handful of chunks from one file don't crowd out
    cross-file synthesis) and a hard item-count ceiling.

    ADR-035 (amends the original hard same-rank-order cap). Live
    evaluation (``docs/ASKAI_ACCURACY_EVALUATION.md`` Q02/Q06) found the
    original cap — "keep the first N candidates for this file, in
    fused-rank order" — reproducibly dropped the one genuinely
    informative chunk from a file in favor of near-empty, boilerplate
    chunks (a bare one-line declaration, an import line) that happened
    to score marginally higher on raw fused score. The fix keeps the
    same protection the cap exists for (no single file can ever exceed
    ``max_per_file`` items, so cross-file diversity is unchanged) but
    changes *which* of a file's candidates fill those slots: the file's
    single best-ranked candidate is always kept (the "most relevant
    chunk from this file" guarantee is never weakened), but the
    remaining slots prefer candidates above a minimal line-span floor
    (see ``_line_span``) over near-empty ones, falling back to strict
    rank order only when there aren't enough substantive candidates to
    fill the remaining slots. This never changes *how many* chunks a
    file contributes, never reorders candidates across files, and never
    looks beyond what retrieval already ranked (no new retrieval call,
    no added latency).

    Args:
        results: Retrieval's ranked, deduplicated results (best first).
        intent: The classified query intent.
        cfg: AI Engine settings (evidence budget).

    Returns:
        The selected subset, in the same (already-ranked) relative order.
    """
    max_per_file = cfg.max_evidence_per_file
    if intent == QueryIntent.IMPLEMENTATION:
        max_per_file += _IMPLEMENTATION_EXTRA_PER_FILE

    by_file: dict[str, list[int]] = {}
    for idx, item in enumerate(results):
        by_file.setdefault(item.file_path, []).append(idx)

    keep: set[int] = set()
    for file_path, indices in by_file.items():
        if len(indices) <= max_per_file:
            keep.update(indices)
            continue

        # The file's top-ranked candidate is always kept, unconditionally —
        # selection never demotes the single most relevant match for a file.
        chosen = [indices[0]]
        rest = indices[1:]
        informative = [i for i in rest if _line_span(results[i]) >= _MIN_INFORMATIVE_LINES]
        boilerplate = [i for i in rest if _line_span(results[i]) < _MIN_INFORMATIVE_LINES]

        remaining_slots = max_per_file - 1
        chosen.extend(informative[:remaining_slots])
        if len(chosen) < max_per_file:
            chosen.extend(boilerplate[: max_per_file - len(chosen)])
        keep.update(chosen)

        if len(informative) > remaining_slots or (boilerplate and len(chosen) < len(indices)):
            logger.debug(
                "Evidence selection: file '%s' has %d candidates (%d informative, %d boilerplate); "
                "kept %d by informativeness-aware per-file cap (max_per_file=%d)",
                file_path, len(indices), len(informative), len(boilerplate), len(chosen), max_per_file,
            )

    selected = [item for idx, item in enumerate(results) if idx in keep][: cfg.max_evidence_items]

    logger.debug(
        "Evidence selection: %d of %d candidates kept (max_items=%d, max_per_file=%d)",
        len(selected), len(results), cfg.max_evidence_items, max_per_file,
    )
    return selected


def _format_evidence_block(index: int, item: EvidenceResult, text: Optional[str]) -> str:
    """Format one evidence item as a clearly-delimited block with its metadata header."""
    location = item.file_path
    if item.symbol_name:
        location += f" ({item.symbol_type or 'symbol'}: {item.symbol_name})"
    if item.start_line is not None and item.end_line is not None:
        location += f", lines {item.start_line}-{item.end_line}"

    header = f"[Evidence {index}] {location} — score {item.final_score:.2f} (source: {', '.join(item.sources)})"
    if not text:
        return f"{header}\n(source text unavailable)"
    return f"{header}\n```\n{text}\n```"


async def build_context(
    session: AsyncSession, repository: Repository, evidence: list[EvidenceResult], intent: QueryIntent, cfg: AISettings,
    intelligence: Optional[RepositoryIntelligence] = None,
) -> tuple[str, list[EvidenceWithText]]:
    """Build the deterministic, budget-bounded context text sent to the LLM.

    ADR-040: evidence text is read via ``read_candidate_text_async``,
    which prefers the persisted ``KnowledgeChunk.content`` (Postgres,
    reachable from every process) over a local disk re-read — the
    disk-only version of this function silently returned no text at all
    in the hosted deployment, where the API process answering a
    question and the indexer process that cloned the repository are two
    separate services with separate, ephemeral disks (see
    ``render.yaml``).

    Args:
        session: The active database session (for the DB-first text lookup).
        repository: The owning repository (for its id, and its local
            clone path if a disk fallback read is needed).
        evidence: The already-selected evidence (see ``select_evidence``).
        intent: The classified query intent.
        cfg: AI Engine settings (context character budget).
        intelligence: The repository's Sprint 2B intelligence summary —
            included as an additional block only for
            ``ARCHITECTURE_OVERVIEW`` questions (reusing the same
            cross-module read ``RetrievalService`` itself already
            performs for entry-point/hotspot boosts).

    Returns:
        ``(context_text, enriched_evidence)`` — the formatted text
        ready for the prompt, and the evidence list enriched with the
        actual source text that was included (for citation verification
        and for the response's evidence list).
    """
    blocks: list[str] = []
    enriched: list[EvidenceWithText] = []
    remaining_budget = cfg.max_context_chars

    if intent == QueryIntent.ARCHITECTURE_OVERVIEW and intelligence is not None:
        summary = (
            f"[Repository Summary] languages={intelligence.languages}, "
            f"entry_points={intelligence.entry_points}, "
            f"architecture_hints={intelligence.architecture_hints}"
        )
        blocks.append(summary)
        remaining_budget -= len(summary)

    # ADR-042: one cheap, small, fixed-size block regardless of intent -- any question type can
    # legitimately turn out to be asking about an external dependency's functionality, not just
    # ARCHITECTURE_OVERVIEW questions (see _build_dependency_context_block's own docstring).
    dependency_block = await _build_dependency_context_block(session, repository)
    if dependency_block is not None and remaining_budget > 0:
        blocks.append(dependency_block)
        remaining_budget -= len(dependency_block)

    for index, item in enumerate(evidence, start=1):
        if remaining_budget <= 0:
            break
        per_item_cap = min(_PER_ITEM_CHAR_CAP, remaining_budget)
        text = await read_candidate_text_async(session, repository, item, max_chars=per_item_cap)
        block = _format_evidence_block(index, item, text)
        if len(block) > remaining_budget:
            break  # keep whole evidence items only — never cut one mid-block
        blocks.append(block)
        remaining_budget -= len(block)
        enriched.append(
            EvidenceWithText(
                file_path=item.file_path, symbol_name=item.symbol_name, symbol_type=item.symbol_type,
                start_line=item.start_line, end_line=item.end_line, retrieval_score=item.final_score,
                retrieval_sources=item.sources, text=text,
            )
        )

    context_text = "\n\n".join(blocks) if blocks else "(no repository evidence retrieved)"
    return context_text, enriched
