"""Retrieval data-access layer — SQLAlchemy queries only, no business logic.

Every query here is deliberately its own targeted, ``LIMIT``-bounded
statement rather than a reuse of Ingestion's ``list_symbols_for_repository``/
``list_relationships`` (which return a repository's *entire* symbol or
relationship set) — loading a whole large repository's symbols into
Python just to filter in-memory is exactly the "large repository
safety" failure mode CLAUDE.md and this sprint's brief both call out.
"""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import case, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import File
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.relationship import Relationship
from app.models.symbol import Symbol


async def search_symbols_by_token(
    session: AsyncSession, repository_id: uuid.UUID, token: str, limit: int, min_similarity: float
) -> list[tuple[Symbol, str, float]]:
    """Lexically match one identifier-like token against symbol names/qualified names.

    Uses ``pg_trgm``'s ``similarity()`` for fuzzy/substring scoring
    (0..1), with an exact case-insensitive match forced to a perfect
    1.0 — a query for ``AuthService`` must rank an exact-named class
    above a merely similar-looking one.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID (isolation boundary).
        token: One identifier-like token extracted from the query.
        limit: Maximum rows to return.
        min_similarity: Trigram similarity floor for a non-exact match.

    Returns:
        ``(symbol, file_path, score)`` tuples, ordered by score descending.
    """
    name_similarity = func.similarity(Symbol.name, token)
    qualified_similarity = func.similarity(Symbol.qualified_name, token)
    fuzzy_score = func.greatest(name_similarity, qualified_similarity)
    score = case(
        (func.lower(Symbol.name) == token.lower(), 1.0),
        (func.lower(Symbol.qualified_name) == token.lower(), 1.0),
        else_=fuzzy_score,
    )

    stmt = (
        select(Symbol, File.path, score.label("score"))
        .join(File, File.id == Symbol.file_id)
        .where(
            File.repository_id == repository_id,
            or_(
                Symbol.name.ilike(f"%{token}%"),
                Symbol.qualified_name.ilike(f"%{token}%"),
                fuzzy_score >= min_similarity,
            ),
        )
        .order_by(score.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return [(row[0], row[1], float(row[2])) for row in result.all()]


async def search_files_by_token(
    session: AsyncSession, repository_id: uuid.UUID, token: str, limit: int, min_similarity: float
) -> list[tuple[File, float]]:
    """Lexically match one token against repository-relative file paths.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID.
        token: One identifier-like token extracted from the query.
        limit: Maximum rows to return.
        min_similarity: Trigram similarity floor for a non-exact match.

    Returns:
        ``(file, score)`` tuples, ordered by score descending.
    """
    path_similarity = func.similarity(File.path, token)
    score = case((func.lower(File.path) == token.lower(), 1.0), else_=path_similarity)

    stmt = (
        select(File, score.label("score"))
        .where(
            File.repository_id == repository_id,
            or_(File.path.ilike(f"%{token}%"), path_similarity >= min_similarity),
        )
        .order_by(score.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return [(row[0], float(row[1])) for row in result.all()]


async def search_chunk_content_by_query(
    session: AsyncSession, repository_id: uuid.UUID, tokens: list[str], limit: int
) -> list[tuple[KnowledgeChunk, str, float]]:
    """Full-text match a query against persisted chunk source text (ADR-032, amended by ADR-034).

    Closes the documented gap in ``search_symbols_by_token``/
    ``search_files_by_token`` (ADR-017/ADR-003): those only ever see
    symbol/file *names*, never a chunk's actual body, so a literal
    string, an error message, an API route, an env var name, or an
    identifier used only inside a function (never in its own
    symbol/file name) was invisible to lexical search entirely. Uses the
    generated ``content_tsv`` column + GIN index added by migration
    ``c3f8a2d1e5b9`` (``to_tsvector('simple', content)`` — the ``simple``
    configuration deliberately does no English stemming/stopwording,
    which would otherwise mangle identifiers).

    ADR-034: ``tokens`` are OR-combined (one ``plainto_tsquery`` per
    token, joined with tsquery's ``||`` operator), not ANDed as one
    ``plainto_tsquery`` over the whole raw question. The original
    ADR-032 implementation passed the entire natural-language question
    to a single ``plainto_tsquery``, which ANDs every lexeme — for a
    ~20-word question this requires all ~20 words to be literally
    present in one chunk, which is close to impossible for real
    questions ("What exact error message does the signup route throw
    when a user tries to register with an email that's already in
    use?" — live-confirmed via direct SQL trace in
    ``docs/ASKAI_ACCURACY_EVALUATION.md`` to return **zero rows** even
    though the exact answer chunk is indexed). OR-combining the
    *already stopword-filtered* content tokens (see
    ``QueryAnalysis.content_tokens``) means a chunk only has to contain
    *some* of the meaningful words to match at all, and
    ``ts_rank``'s own term-frequency/coverage weighting (not proximity —
    this is ``ts_rank``, not ``ts_rank_cd``) naturally still ranks a
    chunk that matches *more* of the query's tokens higher than one that
    matches only one — so an exact multi-word literal (an error message,
    a route, a rare identifier) that shares all its words with the query
    still surfaces at the top, it just no longer requires a literal
    all-stopwords-included substring match to be found at all.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID (isolation boundary).
        tokens: Pre-tokenized, stopword-filtered query words (see
            ``app.retrieval.utils.QueryAnalysis.content_tokens``) — never
            the raw query string; the caller is responsible for
            tokenization/stopword-filtering so this layer stays a pure
            data-access query.
        limit: Maximum rows to return.

    Returns:
        ``(chunk, file_path, score)`` tuples, ordered by
        ``ts_rank`` descending. A chunk with no persisted ``content``
        (not yet backfilled, or excluded by the content-size cap) never
        matches — ``content_tsv`` is generated from ``coalesce(content, '')``,
        which produces an empty, unmatchable tsvector for it. Returns an
        empty list if ``tokens`` is empty (nothing to search for).
    """
    if not tokens:
        return []

    per_token_queries = [func.plainto_tsquery("simple", token) for token in tokens]
    ts_query = per_token_queries[0]
    for query in per_token_queries[1:]:
        ts_query = ts_query.op("||")(query)

    content_tsv = literal_column("content_tsv")
    # Normalization flag 32 rescales as rank/(rank+1), bounding the score to
    # [0, 1) — comparable in scale to pg_trgm's 0..1 similarity() used by the
    # other lexical queries above, since both feed the same
    # ``source_scores["lexical"]`` slot in fusion (``fuse_and_rank`` applies
    # one shared ``weight_lexical`` to whichever lexical query matched).
    rank = func.ts_rank(content_tsv, ts_query, 32)

    stmt = (
        select(KnowledgeChunk, File.path, rank.label("score"))
        .join(File, File.id == KnowledgeChunk.file_id)
        .where(
            KnowledgeChunk.repository_id == repository_id,
            KnowledgeChunk.content.is_not(None),
            content_tsv.op("@@")(ts_query),
        )
        .order_by(rank.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    return [(row[0], row[1], float(row[2])) for row in result.all()]


async def get_chunk_content_by_exact_id(session: AsyncSession, repository_id: uuid.UUID, chunk_id: uuid.UUID) -> Optional[str]:
    """Fetch one chunk's persisted source text by its own id (ADR-040).

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID (isolation boundary).
        chunk_id: The exact ``KnowledgeChunk.id`` to fetch.

    Returns:
        The chunk's persisted ``content``, or ``None`` if the chunk
        doesn't exist, belongs to a different repository, or was never
        backfilled with content (``content IS NULL``).
    """
    stmt = select(KnowledgeChunk.content).where(
        KnowledgeChunk.id == chunk_id,
        KnowledgeChunk.repository_id == repository_id,
        KnowledgeChunk.content.is_not(None),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_chunk_content_by_overlap(
    session: AsyncSession, repository_id: uuid.UUID, file_id: uuid.UUID, start_line: int, end_line: int
) -> Optional[str]:
    """Find a chunk's persisted source text by file + overlapping line range (ADR-040).

    Used when a candidate has no ``chunk_id`` of its own (a symbol/file
    lexical match carries only the symbol's own line range, not a chunk
    id) — picks whichever persisted chunk for this file overlaps the
    candidate's range the most, so a symbol-sized candidate still
    recovers real text instead of nothing.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID (isolation boundary).
        file_id: The file the candidate belongs to.
        start_line: The candidate's first line (1-indexed, inclusive).
        end_line: The candidate's last line (1-indexed, inclusive).

    Returns:
        The best-overlapping chunk's persisted ``content``, or ``None``
        if no chunk for this file has any content.
    """
    overlap_lines = func.least(KnowledgeChunk.end_line, end_line) - func.greatest(KnowledgeChunk.start_line, start_line)
    stmt = (
        select(KnowledgeChunk.content)
        .where(
            KnowledgeChunk.repository_id == repository_id,
            KnowledgeChunk.file_id == file_id,
            KnowledgeChunk.content.is_not(None),
            KnowledgeChunk.start_line <= end_line,
            KnowledgeChunk.end_line >= start_line,
        )
        .order_by(overlap_lines.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_file_content_by_path(session: AsyncSession, repository_id: uuid.UUID, path: str) -> Optional[str]:
    """Reconstruct a specific file's full persisted source text by its exact repository-relative path (ADR-042).

    Used to read a small, known-path manifest file (``package.json``, ``requirements.txt``) for
    dependency-attribution context — never a disk read (see ADR-040's DB-first principle), so this
    works identically in the hosted deployment's two-service topology.

    A file this small is not always exactly one chunk — a manifest with enough dependencies
    (Express's own ``package.json`` is one real example, live-reproduced) still gets split into
    several overlapping fallback windows the same way any other no-top-level-symbol file does
    (ADR-033). Taking only the first chunk, as an earlier version of this function did, silently
    returns a truncated, usually-invalid-JSON prefix — this reconstructs the whole file by walking
    every persisted chunk for this path in line order and only appending each one's *new* lines
    (skipping whatever a previous chunk's range already covered), rather than naively concatenating
    overlapping windows.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID (isolation boundary).
        path: The exact repository-relative file path (e.g. ``"package.json"``).

    Returns:
        The file's full persisted content (reassembled from however many chunks it took), or
        ``None`` if the file doesn't exist, was never chunked, or its content was never persisted
        (pre-ADR-032 data). A chunk with no line range (should not happen for a fallback-chunked
        file, but guarded against) is skipped rather than raising.
    """
    stmt = (
        select(KnowledgeChunk.content, KnowledgeChunk.start_line, KnowledgeChunk.end_line)
        .join(File, File.id == KnowledgeChunk.file_id)
        .where(
            KnowledgeChunk.repository_id == repository_id,
            File.path == path,
            KnowledgeChunk.content.is_not(None),
        )
        .order_by(KnowledgeChunk.start_line.asc())
    )
    result = await session.execute(stmt)
    rows = result.all()
    if not rows:
        return None

    lines: list[str] = []
    next_needed_line = 1
    for content, start_line, end_line in rows:
        if start_line is None or end_line is None:
            continue
        chunk_lines = content.splitlines()
        skip = max(0, next_needed_line - start_line)
        lines.extend(chunk_lines[skip:])
        next_needed_line = max(next_needed_line, end_line + 1)
    return "\n".join(lines) if lines else None


async def get_symbols_by_qualified_names(
    session: AsyncSession, repository_id: uuid.UUID, qualified_names: list[str], limit: int
) -> list[tuple[Symbol, str]]:
    """Resolve relationship endpoints (qualified-name strings) back to symbol rows.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID.
        qualified_names: Qualified names to resolve (deduplicated by the caller).
        limit: Maximum rows to return.

    Returns:
        ``(symbol, file_path)`` tuples for whichever names matched a
        real symbol — an unresolvable name (e.g. an external package)
        simply contributes no rows.
    """
    if not qualified_names:
        return []
    stmt = (
        select(Symbol, File.path)
        .join(File, File.id == Symbol.file_id)
        .where(File.repository_id == repository_id, Symbol.qualified_name.in_(qualified_names))
        .limit(limit)
    )
    result = await session.execute(stmt)
    return [(row[0], row[1]) for row in result.all()]


async def get_relationships_touching(
    session: AsyncSession, repository_id: uuid.UUID, qualified_names: list[str], limit: int
) -> list[Relationship]:
    """Fetch relationships where any seed symbol is the source or target — one hop only.

    Deliberately not recursive: expanding transitively (callers of
    callers, etc.) is the "unrestricted graph traversal" this sprint
    explicitly excludes.

    Args:
        session: The active database session.
        repository_id: The owning repository's UUID.
        qualified_names: Seed symbols' qualified names.
        limit: Maximum rows to return.

    Returns:
        Matching relationship rows.
    """
    if not qualified_names:
        return []
    stmt = (
        select(Relationship)
        .where(
            Relationship.repository_id == repository_id,
            or_(Relationship.source_symbol.in_(qualified_names), Relationship.target_symbol.in_(qualified_names)),
        )
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_symbol_by_id(session: AsyncSession, symbol_id: uuid.UUID) -> Optional[tuple[Symbol, str]]:
    """Fetch one symbol and its owning file's path by id.

    Args:
        session: The active database session.
        symbol_id: The symbol's UUID.

    Returns:
        ``(symbol, file_path)``, or ``None`` if not found.
    """
    stmt = select(Symbol, File.path).join(File, File.id == Symbol.file_id).where(Symbol.id == symbol_id)
    result = await session.execute(stmt)
    row = result.first()
    return (row[0], row[1]) if row else None


async def get_symbols_by_ids(session: AsyncSession, symbol_ids: list[uuid.UUID]) -> dict[uuid.UUID, Symbol]:
    """Bulk-resolve symbol ids to their rows — one query, not one per candidate.

    Used to enrich semantic-search hits (Qdrant's payload carries a
    ``symbol_id`` but not the symbol's name/qualified name/type) after
    ranking, bounded to the final top-K results rather than every raw
    candidate — evidence quality for the results actually returned,
    without inflating retrieval-time DB load for the ones discarded.

    Args:
        session: The active database session.
        symbol_ids: Symbol ids to resolve (deduplicated by the caller
            not required — duplicates are harmless).

    Returns:
        Mapping of symbol id to its row, containing only ids that
        resolved to a real symbol.
    """
    if not symbol_ids:
        return {}
    stmt = select(Symbol).where(Symbol.id.in_(set(symbol_ids)))
    result = await session.execute(stmt)
    return {symbol.id: symbol for symbol in result.scalars().all()}
