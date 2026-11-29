"""Knowledge indexing pipeline — chunk, embed, and persist a repository's source.

Per CLAUDE.md §6, this stays inside the Knowledge module, which is the
only module allowed to write to Qdrant (ADR-provided boundary already
established for the Repository/Ingestion split). Chained directly
after Sprint 2B's ``RepositoryIntelligenceService.analyze_repository``
in the same background-task session (see
``parsing_service.run_parsing_pipeline``) — sequential, not a new
concurrent task, so it carries no new deadlock risk.

Latency-critical design choices:
- File-level fast path: a file whose own content hash and the active
  embedding version both already match its existing chunks is skipped
  entirely — no disk read for chunking, no model call, no Qdrant call.
- Chunk-level cache: within a changed file, only chunks whose *own*
  text hash isn't already cached in Redis reach the embedding model;
  identical code (duplicated across files/repos, e.g. license headers)
  reuses one cached vector.
- Batched embedding: all of one file's cache-misses are embedded in a
  single model call, not one call per chunk.
- Failure isolation: one file's read/decode/embedding failure is
  logged and skipped; it never aborts the rest of the repository.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.qdrant import get_qdrant_client
from app.db.redis import get_redis_client
from app.ingestion import repository as ingestion_db
from app.ingestion.utils import IGNORED_FILENAMES, IGNORED_SUFFIXES
from app.knowledge import qdrant_store
from app.knowledge import repository as knowledge_db
from app.knowledge.chunking import chunk_file
from app.knowledge.embedding import get_cached_embeddings, get_embedding_provider, set_cached_embeddings
from app.knowledge.exceptions import EMBEDDING_ABORT_ERRORS
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_index_state import KnowledgeIndexState
from app.repository import repository as repository_db
from app.repository.utils import resolve_repository_file_path

logger = logging.getLogger("codesage.knowledge.service")

# Generated/vendor-file exclusion is owned by the Ingestion module's
# scanner (``ingestion/utils.py``: ``IGNORED_FILENAMES``/``IGNORED_SUFFIXES``,
# plus .gitignore-awareness and a scan-time size cap) — reused here rather
# than kept as a second, narrower, independently-drifting list. In normal
# operation an excluded file never even reaches this stage (it has no
# ``File`` row at all, per the scan), so this is a defense-in-depth check
# for rows that predate the broader scan-time filtering (e.g. a repository
# scanned before this pass, not yet re-scanned).
#
# A second, independent line of defense: any file this large (bytes) is
# skipped regardless of name — catches generated/vendor/data files not on
# any named-pattern list, so a single unanticipated huge file can never
# reproduce the ONNX out-of-memory failure that an unbounded fallback-chunk
# previously triggered (observed live: a ~384MB single-allocation failure
# embedding `package-lock.json`). Deliberately smaller than the scanner's
# own (metadata-only) size cap, since this one bounds what reaches the
# embedding model's memory budget specifically.
_MAX_FILE_SIZE_FOR_EMBEDDING_BYTES = 512_000

# ADR-032: cap on how much of a chunk's own text is persisted into
# ``KnowledgeChunk.content`` for lexical full-text search. Chunking
# (``chunking.py::MAX_CHUNK_CHARS`` = 3,500) already keeps the overwhelming
# majority of chunks well under this, so the cap is deliberately set a good
# margin above that rather than exactly at it — it only ever bites a
# pathological chunk chunking itself failed to bound, not a normal one.
# Truncating (rather than storing ``NULL``) keeps the already-chunked
# window's leading text lexically searchable, mirroring the precedent in
# ``retrieval/reranking.py::read_candidate_text``, which truncates the same
# way rather than dropping a chunk's text entirely.
_MAX_CHUNK_CONTENT_CHARS = 10_000


def _is_excluded_from_knowledge_indexing(path: str) -> bool:
    """Whether a file is a known generated/vendor artifact, never embedded.

    Args:
        path: The file's repository-relative path.

    Returns:
        True if this file should be skipped entirely by knowledge indexing.
    """
    filename = Path(path).name
    if filename in IGNORED_FILENAMES:
        return True
    return filename.endswith(IGNORED_SUFFIXES)


class KnowledgeService:
    """Chunks, embeds, and persists a repository's indexable source files."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the service.

        Args:
            session: The database session this indexing run uses
                exclusively (shared with the parsing/intelligence steps
                that precede it — see module docstring).
        """
        self._session = session

    async def index_repository(self, repository_id: uuid.UUID) -> KnowledgeIndexState:
        """Run the full knowledge-indexing pipeline for a repository.

        Args:
            repository_id: The repository to index; must already be
                parsed (Sprint 2A) — symbols are read as-is, never
                re-derived here.

        Returns:
            The persisted (or updated) knowledge-index-state row.
        """
        state = await knowledge_db.get_index_state(self._session, repository_id)
        if state is None:
            state = await knowledge_db.create_index_state(
                self._session, KnowledgeIndexState(repository_id=repository_id, status="pending")
            )
        state.status = "indexing"
        state.progress = 0
        state.error_message = None
        await knowledge_db.save_index_state(self._session, state)
        logger.info("Knowledge index %s transitioning to INDEXING for repository %s", state.id, repository_id)

        total_started = time.perf_counter()
        chunking_ms = 0
        embedding_ms = 0
        upsert_ms = 0
        files_considered = 0
        files_skipped = 0
        files_failed = 0
        chunks_from_cache = 0
        chunks_embedded_fresh = 0

        try:
            repository = await repository_db.get_by_id(self._session, repository_id)
            if repository is None:
                raise ValueError(f"Repository '{repository_id}' was not found.")

            files = await ingestion_db.list_files(self._session, repository_id)
            symbols = await ingestion_db.list_symbols_for_repository(self._session, repository_id)
            symbols_by_file: dict[uuid.UUID, list] = {}
            for symbol in symbols:
                symbols_by_file.setdefault(symbol.file_id, []).append(symbol)

            settings = get_settings()
            embedding_version = settings.llm.embedding_version
            provider = get_embedding_provider()
            redis_client = get_redis_client()
            qdrant_client = get_qdrant_client()
            batch_size = max(1, settings.llm.knowledge_file_batch_size)

            eligible_files = [
                file_row
                for file_row in files
                if file_row.language and not _is_excluded_from_knowledge_indexing(file_row.path)
            ]
            total_files = len(files)
            processed = total_files - len(eligible_files)
            # Progress is reported after each *batch* of files rather than
            # after each individual file — the expensive, network-bound
            # work (embedding calls, Qdrant upserts) is now pooled per
            # batch, so there is no per-file point left to report after
            # without reintroducing the per-file DB-write overhead this
            # pass specifically targets.
            if processed:
                state.progress = int(processed / total_files * 100) if total_files else 100
                await knowledge_db.save_index_state(self._session, state)

            for batch_start in range(0, len(eligible_files), batch_size):
                batch = eligible_files[batch_start : batch_start + batch_size]
                files_considered += len(batch)
                try:
                    batch_result = await self._index_file_batch(
                        repository=repository,
                        batch=batch,
                        symbols_by_file=symbols_by_file,
                        embedding_version=embedding_version,
                        provider=provider,
                        redis_client=redis_client,
                        qdrant_client=qdrant_client,
                        cache_ttl_seconds=settings.llm.embedding_cache_ttl_seconds,
                        provider_batch_size=provider.batch_size,
                    )
                except EMBEDDING_ABORT_ERRORS:
                    # Quota exhausted / provider down / bad credentials: every remaining batch
                    # would fail the same way. Stop and report it, rather than marking each
                    # file failed and finishing as "ready". Finished batches are kept, and a
                    # re-run skips them (file hash + embedding version fast path).
                    raise
                except Exception:  # noqa: BLE001 -- isolate this batch, keep indexing the rest
                    files_failed += len(batch)
                    logger.exception(
                        "Knowledge indexing failed for a batch of %d file(s) in repository %s "
                        "(first: '%s'); marking the whole batch failed and continuing",
                        len(batch), repository_id, batch[0].path,
                    )
                else:
                    chunking_ms += batch_result.chunking_ms
                    embedding_ms += batch_result.embedding_ms
                    upsert_ms += batch_result.upsert_ms
                    chunks_from_cache += batch_result.chunks_from_cache
                    chunks_embedded_fresh += batch_result.chunks_embedded_fresh
                    files_skipped += batch_result.files_skipped
                    files_failed += batch_result.files_failed

                processed += len(batch)
                state.progress = int(processed / total_files * 100) if total_files else 100
                await knowledge_db.save_index_state(self._session, state)

            state.status = "ready"
            state.progress = 100
            state.embedding_model_version = embedding_version
            state.total_files_considered = files_considered
            state.total_files_skipped_unchanged = files_skipped
            state.total_files_failed = files_failed
            state.total_chunks = await knowledge_db.count_chunks(self._session, repository_id)
            state.total_chunks_from_cache = chunks_from_cache
            state.total_chunks_embedded_fresh = chunks_embedded_fresh
            state.last_indexed_at = datetime.now(timezone.utc)
            state.chunking_ms = chunking_ms
            state.embedding_ms = embedding_ms
            state.upsert_ms = upsert_ms
            state.total_ms = int((time.perf_counter() - total_started) * 1000)
            await knowledge_db.save_index_state(self._session, state)

            logger.info(
                "Knowledge index %s transitioned to READY for repository %s: "
                "files_considered=%d skipped_unchanged=%d failed=%d total_chunks=%d "
                "from_cache=%d embedded_fresh=%d chunking_ms=%d embedding_ms=%d upsert_ms=%d total_ms=%d",
                state.id, repository_id, files_considered, files_skipped, files_failed, state.total_chunks,
                chunks_from_cache, chunks_embedded_fresh, chunking_ms, embedding_ms, upsert_ms, state.total_ms,
            )
        except Exception as exc:  # noqa: BLE001 -- record failure, never crash the calling background task
            state.status = "failed"
            state.error_message = str(exc)
            await knowledge_db.save_index_state(self._session, state)
            logger.exception("Knowledge indexing failed for repository %s", repository_id)

        return state

    async def _index_file_batch(
        self, *, repository, batch, symbols_by_file, embedding_version, provider, redis_client, qdrant_client,
        cache_ttl_seconds: int, provider_batch_size: int,
    ) -> "_BatchIndexResult":
        """Index a batch of files with one pooled embedding call and one pooled upsert.

        Per-file fast-path skip (content hash + embedding version
        unchanged) still applies per file. Across the remaining files in
        the batch: one Redis ``MGET`` for every chunk hash, one embedding-
        model call for every cache miss (instead of one call per file),
        and one Qdrant upsert for every fresh point (instead of one call
        per file) — directly reducing the fixed per-call overhead that
        previously scaled with file count rather than chunk count.

        A read/decode failure for one file in the batch is isolated to
        that file; a failure in the pooled embed/upsert/DB-write step
        (rare — e.g. Qdrant unreachable) fails the whole batch, which the
        caller counts as every file in it failing. This trades file-level
        failure isolation for batch-level isolation as the cost of
        pooling calls across files — documented, not accidental.

        Returns:
            Aggregated per-batch timings and counts.
        """
        prepared: list[_PreparedFile] = []
        files_skipped = 0
        files_failed = 0
        chunking_ms_total = 0

        for file_row in batch:
            absolute_path = resolve_repository_file_path(repository.local_path, file_row.path)
            if absolute_path is None:
                files_failed += 1
                logger.warning(
                    "Skipping knowledge indexing for '%s': path does not resolve inside the repository clone",
                    file_row.path,
                )
                continue
            try:
                source_bytes = absolute_path.read_bytes()
            except (OSError, UnicodeDecodeError) as exc:
                files_failed += 1
                logger.warning("Skipping knowledge indexing for '%s': %s", file_row.path, exc)
                continue

            if len(source_bytes) > _MAX_FILE_SIZE_FOR_EMBEDDING_BYTES:
                logger.warning(
                    "Skipping knowledge indexing for '%s': %d bytes exceeds the %d-byte embedding size cap",
                    file_row.path, len(source_bytes), _MAX_FILE_SIZE_FOR_EMBEDDING_BYTES,
                )
                files_skipped += 1
                continue

            file_hash = hashlib.sha256(source_bytes).hexdigest()
            if await knowledge_db.is_file_up_to_date(self._session, file_row.id, file_hash, embedding_version):
                files_skipped += 1
                continue

            try:
                source_text = source_bytes.decode("utf-8")
                chunk_started = time.perf_counter()
                draft_chunks = chunk_file(source_text, symbols_by_file.get(file_row.id, []))
                chunking_ms_total += int((time.perf_counter() - chunk_started) * 1000)
            except (OSError, UnicodeDecodeError) as exc:
                files_failed += 1
                logger.warning("Skipping knowledge indexing for '%s': %s", file_row.path, exc)
                continue

            prepared.append(
                _PreparedFile(file_row=file_row, file_hash=file_hash, draft_chunks=draft_chunks, chunking_ms=0)
            )

        if not prepared:
            return _BatchIndexResult(
                chunking_ms=chunking_ms_total, embedding_ms=0, upsert_ms=0,
                chunks_from_cache=0, chunks_embedded_fresh=0, files_skipped=files_skipped, files_failed=files_failed,
            )

        stale_file_ids = [item.file_row.id for item in prepared]
        old_ids = await knowledge_db.get_chunk_ids_for_files(self._session, stale_file_ids)
        if old_ids:
            await knowledge_db.delete_chunks_for_files(self._session, stale_file_ids)
            await qdrant_store.delete_points_by_ids(qdrant_client, old_ids)

        all_drafts = [draft for item in prepared for draft in item.draft_chunks]
        if not all_drafts:
            return _BatchIndexResult(
                chunking_ms=chunking_ms_total, embedding_ms=0, upsert_ms=0,
                chunks_from_cache=0, chunks_embedded_fresh=0, files_skipped=files_skipped, files_failed=files_failed,
            )

        hashes = [draft.content_hash for draft in all_drafts]
        cached = await get_cached_embeddings(redis_client, embedding_version, hashes)
        misses = [draft for draft in all_drafts if draft.content_hash not in cached]

        # Pooling every file-batch's misses into ONE ``provider.embed()``
        # call (rather than one call per file) is the whole point of this
        # cross-file batching pass — but live validation on a real
        # repository (sujeet-agrahari/nodejs-microservices-example)
        # surfaced a real regression from doing that *unconditionally*:
        # with ~25 files' worth of misses pooled into a single call, the
        # ONNX runtime's attention computation requested a 336MB
        # allocation and crashed (`BFCArena::AllocateRawInternal`) — the
        # same failure class the 512KB per-file size cap was built to
        # prevent, now reproduced by aggregate batch size instead of a
        # single oversized file. ``FastEmbedProvider`` already threads an
        # ``embedding_batch_size`` through to the model, but that alone
        # did not bound the actual memory spike in practice on this
        # machine/runtime combination — capping sub-batches explicitly
        # here, ourselves, is the defensive fix: still far fewer calls
        # than one-per-file (bounded by chunk count, not file count), but
        # with a hard, measured ceiling on any single call's input size.
        embed_started = time.perf_counter()
        fresh_vectors: list[list[float]] = []
        embed_sub_batch_size = max(1, provider_batch_size)
        for sub_start in range(0, len(misses), embed_sub_batch_size):
            sub_batch = misses[sub_start : sub_start + embed_sub_batch_size]
            # In a worker thread: hosted providers block on the network (with retry sleeps),
            # local ONNX inference blocks on the CPU; neither should stall the event loop.
            fresh_vectors.extend(await asyncio.to_thread(provider.embed, [draft.text for draft in sub_batch]))
        embedding_ms = int((time.perf_counter() - embed_started) * 1000)

        fresh_by_hash: dict[str, list[float]] = {}
        for draft, vector in zip(misses, fresh_vectors):
            fresh_by_hash.setdefault(draft.content_hash, vector)
        if fresh_by_hash:
            await set_cached_embeddings(redis_client, embedding_version, fresh_by_hash, cache_ttl_seconds)

        rows: list[KnowledgeChunk] = []
        points = []
        for item in prepared:
            file_row = item.file_row
            for draft in item.draft_chunks:
                vector = cached.get(draft.content_hash) or fresh_by_hash.get(draft.content_hash)
                if vector is None:
                    continue  # only reachable if the embedding call itself silently dropped an input
                chunk_id = uuid.uuid4()
                symbol_uuid = uuid.UUID(draft.symbol_id) if draft.symbol_id else None
                rows.append(
                    KnowledgeChunk(
                        id=chunk_id, repository_id=repository.id, file_id=file_row.id, symbol_id=symbol_uuid,
                        chunk_index=draft.chunk_index, chunk_type=draft.chunk_type,
                        start_line=draft.start_line, end_line=draft.end_line, char_count=len(draft.text),
                        language=file_row.language, content_hash=draft.content_hash,
                        file_content_hash=item.file_hash, embedding_model_version=embedding_version,
                        content=draft.text[:_MAX_CHUNK_CONTENT_CHARS],
                    )
                )
                points.append(
                    qdrant_store.build_point(
                        chunk_id, vector, repository_id=repository.id, file_id=file_row.id, symbol_id=symbol_uuid,
                        file_path=file_row.path, language=file_row.language, chunk_type=draft.chunk_type,
                        start_line=draft.start_line, end_line=draft.end_line,
                        content_hash=draft.content_hash, embedding_model_version=embedding_version,
                    )
                )

        upsert_started = time.perf_counter()
        await qdrant_store.upsert_points(qdrant_client, points)
        upsert_ms = int((time.perf_counter() - upsert_started) * 1000)

        await knowledge_db.insert_chunks(self._session, rows)

        return _BatchIndexResult(
            chunking_ms=chunking_ms_total, embedding_ms=embedding_ms, upsert_ms=upsert_ms,
            chunks_from_cache=len(all_drafts) - len(misses), chunks_embedded_fresh=len(misses),
            files_skipped=files_skipped, files_failed=files_failed,
        )


class _PreparedFile:
    """One file's read+hashed+chunked (but not yet embedded) state, within a batch."""

    __slots__ = ("file_row", "file_hash", "draft_chunks", "chunking_ms")

    def __init__(self, *, file_row, file_hash: str, draft_chunks: list, chunking_ms: int) -> None:
        self.file_row = file_row
        self.file_hash = file_hash
        self.draft_chunks = draft_chunks
        self.chunking_ms = chunking_ms


class _BatchIndexResult:
    """Per-batch timing and cache-hit/miss/skip/fail counters, aggregated by the caller."""

    __slots__ = (
        "chunking_ms", "embedding_ms", "upsert_ms", "chunks_from_cache", "chunks_embedded_fresh",
        "files_skipped", "files_failed",
    )

    def __init__(
        self, *, chunking_ms: int, embedding_ms: int, upsert_ms: int, chunks_from_cache: int,
        chunks_embedded_fresh: int, files_skipped: int, files_failed: int,
    ) -> None:
        self.chunking_ms = chunking_ms
        self.embedding_ms = embedding_ms
        self.upsert_ms = upsert_ms
        self.chunks_from_cache = chunks_from_cache
        self.chunks_embedded_fresh = chunks_embedded_fresh
        self.files_skipped = files_skipped
        self.files_failed = files_failed
