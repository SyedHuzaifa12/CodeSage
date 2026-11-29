"""Lexical/keyword retrieval — PostgreSQL trigram + full-text search.

Two complementary layers:
- ``pg_trgm`` similarity/``ILIKE`` over symbol names/qualified names and
  file paths (unchanged — Sprint 4's original scope).
- (ADR-032) Postgres full-text search (``tsvector``/``ts_rank``) over
  persisted chunk source text, closing the gap ADR-017/ADR-003
  documented as an accepted limitation: a literal string, error message,
  API route, env var name, or identifier used only inside a function
  body (never in its own symbol/file name) is now reachable lexically,
  not only semantically.
"""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.candidates import Candidate, dedup_key_for
from app.retrieval.repository import search_chunk_content_by_query, search_files_by_token, search_symbols_by_token
from app.retrieval.utils import QueryAnalysis

logger = logging.getLogger("codesage.retrieval.lexical")


async def get_lexical_candidates(
    *, session: AsyncSession, repository_id: uuid.UUID, analysis: QueryAnalysis, limit: int, min_similarity: float,
) -> list[Candidate]:
    """Match a query against symbol/file names and (ADR-032) chunk source text.

    Runs one bounded query per token (already capped by
    ``QueryAnalysis.identifier_tokens``'s own limit) against symbol
    names/qualified names and file paths — an exact identifier like
    ``getUserById`` needs to match even when it's one word inside a
    much longer natural-language question. Separately, runs one
    full-text query over the whole normalized query against persisted
    chunk text (``search_chunk_content_by_query``), which is what
    reaches a literal string/error message/identifier inside a function
    body that the name-only queries above cannot see.

    Args:
        session: The active database session.
        repository_id: The repository to search within.
        analysis: The parsed query (see ``retrieval/utils.py``).
        limit: Maximum candidates *per token* (and, separately, for the
            chunk-content query) — the caller bounds the total via
            deduplication and the top-K cutoff, not this call.
        min_similarity: Trigram similarity floor for a non-exact match.

    Returns:
        Candidates with a ``"lexical"`` source score, empty if the
        query had no usable identifier tokens and normalized to nothing.
    """
    candidates: list[Candidate] = []

    for token in analysis.identifier_tokens:
        symbol_rows = await search_symbols_by_token(session, repository_id, token, limit, min_similarity)
        for symbol, file_path, score in symbol_rows:
            candidates.append(
                Candidate(
                    dedup_key=dedup_key_for(chunk_id=None, file_id=symbol.file_id, symbol_id=symbol.id),
                    repository_id=repository_id,
                    file_id=symbol.file_id,
                    file_path=file_path,
                    symbol_id=symbol.id,
                    symbol_name=symbol.name,
                    qualified_name=symbol.qualified_name,
                    symbol_type=symbol.symbol_type,
                    start_line=symbol.start_line,
                    end_line=symbol.end_line,
                    source_scores={"lexical": score},
                    reasons=[f"symbol name matches '{token}' (similarity {score:.2f})"],
                )
            )

        file_rows = await search_files_by_token(session, repository_id, token, limit, min_similarity)
        for file_row, score in file_rows:
            candidates.append(
                Candidate(
                    dedup_key=dedup_key_for(chunk_id=None, file_id=file_row.id, symbol_id=None),
                    repository_id=repository_id,
                    file_id=file_row.id,
                    file_path=file_row.path,
                    language=file_row.language,
                    source_scores={"lexical": score},
                    reasons=[f"file path matches '{token}' (similarity {score:.2f})"],
                )
            )

    # ADR-032/ADR-034: one full-text query over the query's content words,
    # OR-combined (see ``search_chunk_content_by_query``'s docstring for
    # why this is OR, not one ``plainto_tsquery`` AND-ing the whole raw
    # question). Gated on "has at least one usable content token" (not
    # just "query is non-blank") — the ``simple`` text-search
    # configuration does no stopword filtering, so an all-stopword query
    # ("where is the implementation") would otherwise still run a
    # full-corpus search for common words like "the"/"is", which is
    # exactly the noise ``QueryAnalysis``'s stopword list exists to
    # filter out. Uses ``content_tokens`` (not ``identifier_tokens``):
    # the latter is deliberately capped small for the symbol/file-name
    # fan-out above and would silently drop most of a long natural-
    # language question's meaningful words.
    if analysis.content_tokens:
        chunk_rows = await search_chunk_content_by_query(session, repository_id, analysis.content_tokens, limit)
        for chunk, file_path, score in chunk_rows:
            candidates.append(
                Candidate(
                    dedup_key=dedup_key_for(chunk_id=chunk.id, file_id=chunk.file_id, symbol_id=chunk.symbol_id),
                    repository_id=repository_id,
                    file_id=chunk.file_id,
                    file_path=file_path,
                    chunk_id=chunk.id,
                    symbol_id=chunk.symbol_id,
                    language=chunk.language,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    source_scores={"lexical": score},
                    reasons=[f"chunk text matches query (ts_rank {score:.3f})"],
                )
            )

    return candidates
