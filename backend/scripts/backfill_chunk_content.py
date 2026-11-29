"""ADR-032 data migration: backfill `KnowledgeChunk.content` for pre-existing rows.

Context (see ARCHITECTURE_DECISIONS.md ADR-032 and `docs/ASKAI_ACCURACY_AUDIT.md`):
before this change, no table in Postgres stored a chunk's actual source
text — `KnowledgeChunk` persisted only its line range, and lexical search
(ADR-017/ADR-003) was therefore scoped to symbol/file metadata only. The
`c3f8a2d1e5b9` migration added a nullable `content` column (plus a
generated `tsvector` + GIN index for full-text search), but every chunk
row indexed before that migration has `content IS NULL` until this script
runs.

This script re-reads each such chunk's exact source lines from the
repository's local disk clone — the same approach
`retrieval/reranking.py::read_candidate_text` already uses at query time —
and fills in `content`, **without re-chunking, re-embedding, or touching
Qdrant in any way**. Only one column, on already-existing rows, is written.

Per-repository gating mirrors `normalize_repository_paths.py`'s philosophy
exactly:
- A repository whose `indexing_status` is not `"indexed"` has incomplete/
  stale data already; its chunks are flagged, not backfilled, and not
  force-reindexed.
- A repository whose local clone is genuinely missing (`local_path` doesn't
  resolve to a present `.git` checkout) is flagged, not re-cloned by this
  script (re-cloning is `normalize_repository_paths.py --reclone-missing`'s
  job, not this one's — doing it here too would duplicate that decision
  point and its network-access/opt-in tradeoffs).
- A chunk whose file can no longer be read (deleted/renamed/binary since
  indexing) or whose stored line range no longer resolves within the
  current file is flagged per-chunk and left with `content IS NULL` —
  exactly the same "insufficient evidence, not a crash" posture
  `read_candidate_text` already uses for the identical failure mode.

Safe, repeatable, recoverable:
- Idempotent — only chunks with `content IS NULL` are ever selected; a
  chunk already backfilled is a no-op on every re-run.
- Batched reads/writes per file (one disk read serves every chunk of that
  file) and committed per repository — a run interrupted partway through
  leaves already-backfilled rows backfilled and simply resumes on the rest
  next time.
- `--dry-run` reports every action this script *would* take without
  changing anything.

Usage (from the `backend/` directory, with Postgres reachable):

    python -m scripts.backfill_chunk_content --dry-run
    python -m scripts.backfill_chunk_content
    python -m scripts.backfill_chunk_content --only <repository-id>
    python -m scripts.backfill_chunk_content --batch-size 500
"""
from __future__ import annotations

import argparse
import asyncio
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select

from app.db.postgres import close_postgres_connection, get_session_factory
from app.ingestion import repository as ingestion_db
from app.knowledge.service import _MAX_CHUNK_CONTENT_CHARS  # noqa: PLC2701 - same cap the live pipeline applies
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.repository import Repository
from app.repository.utils import local_clone_exists, normalize_path_string, resolve_repository_file_path


@dataclass
class Report:
    backfilled_chunks: int = 0
    backfilled_repositories: list[str] = field(default_factory=list)
    already_backfilled: list[str] = field(default_factory=list)
    needs_full_reindex_not_indexed: list[str] = field(default_factory=list)
    clone_missing: list[str] = field(default_factory=list)
    chunks_unreadable: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


async def _process_repository(
    session, repository: Repository, *, dry_run: bool, batch_size: int, report: Report
) -> None:
    label = f"{repository.name!r} ({repository.id})"

    pending = (
        (
            await session.execute(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.repository_id == repository.id, KnowledgeChunk.content.is_(None))
                .order_by(KnowledgeChunk.file_id, KnowledgeChunk.chunk_index)
            )
        )
        .scalars()
        .all()
    )
    if not pending:
        report.already_backfilled.append(label)
        return

    if repository.indexing_status != "indexed":
        report.needs_full_reindex_not_indexed.append(
            f"{label}: {len(pending)} chunk(s) missing content, but indexing_status="
            f"{repository.indexing_status!r} (existing data is incomplete/stale) -> needs a full reindex, not a backfill"
        )
        return

    normalized_local_path = normalize_path_string(repository.local_path)
    if not normalized_local_path or not local_clone_exists(_as_path(normalized_local_path)):
        report.clone_missing.append(
            f"{label}: {len(pending)} chunk(s) missing content, but the local clone is missing "
            "-> run normalize_repository_paths.py --reclone-missing first, then re-run this script"
        )
        return

    files_by_id = {f.id: f for f in await ingestion_db.list_files(session, repository.id)}

    # One disk read serves every pending chunk of that file.
    text_cache: dict[uuid.UUID, list[str] | None] = {}
    unreadable = 0
    filled = 0

    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        for chunk in batch:
            if chunk.file_id not in text_cache:
                file_row = files_by_id.get(chunk.file_id)
                text_cache[chunk.file_id] = _read_file_lines(repository.local_path, file_row.path) if file_row else None

            lines = text_cache[chunk.file_id]
            if lines is None:
                unreadable += 1
                continue
            if chunk.start_line < 1 or chunk.end_line > len(lines) or chunk.start_line > chunk.end_line:
                unreadable += 1
                continue

            text = "\n".join(lines[chunk.start_line - 1 : chunk.end_line])
            if not text.strip():
                unreadable += 1
                continue

            if not dry_run:
                chunk.content = text[:_MAX_CHUNK_CONTENT_CHARS]
            filled += 1

        if not dry_run:
            await session.flush()

    if not dry_run:
        await session.commit()

    if filled:
        report.backfilled_chunks += filled
        report.backfilled_repositories.append(
            f"{label}: {filled}/{len(pending)} chunk(s) backfilled" + (" (dry run)" if dry_run else "")
        )
    if unreadable:
        report.chunks_unreadable.append(
            f"{label}: {unreadable}/{len(pending)} chunk(s) could not be re-read "
            "(file deleted/renamed/binary, or stored line range no longer resolves)"
        )


def _read_file_lines(local_path: str, relative_path: str) -> list[str] | None:
    """Read one repository file's full text as lines, or ``None`` if it can't be read."""
    absolute_path = resolve_repository_file_path(local_path, relative_path)
    if absolute_path is None:
        return None
    try:
        return absolute_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None


def _as_path(normalized: str):
    from pathlib import Path

    return Path(normalized)


async def run(*, dry_run: bool, only: uuid.UUID | None, batch_size: int) -> Report:
    report = Report()
    factory = get_session_factory()
    async with factory() as session:
        query = select(Repository).where(Repository.status != "deleted")
        if only is not None:
            query = query.where(Repository.id == only)
        repositories = (await session.execute(query)).scalars().all()

        for repository in repositories:
            try:
                await _process_repository(session, repository, dry_run=dry_run, batch_size=batch_size, report=report)
            except Exception as exc:  # noqa: BLE001 - one repository's failure must not abort the run
                await session.rollback()
                report.failed.append(f"{repository.name!r} ({repository.id}): backfill failed: {exc}")

    return report


def _print_report(report: Report, *, dry_run: bool) -> None:
    mode = "DRY RUN — nothing was changed" if dry_run else "APPLIED"
    print(f"\n=== ADR-032 knowledge_chunks.content backfill ({mode}) ===")
    print(f"\nTotal chunks backfilled: {report.backfilled_chunks}")
    for title, items in (
        ("Repositories backfilled", report.backfilled_repositories),
        ("Already backfilled (no-op)", report.already_backfilled),
        ("Needs full reindex (indexing_status != 'indexed')", report.needs_full_reindex_not_indexed),
        ("Local clone missing (run normalize_repository_paths.py --reclone-missing first)", report.clone_missing),
        ("Chunks that could not be re-read", report.chunks_unreadable),
        ("Failed", report.failed),
    ):
        if not items:
            continue
        print(f"\n{title}:")
        for item in items:
            print(f"  - {item}")
    print()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Report what would change without changing anything.")
    parser.add_argument("--only", type=uuid.UUID, default=None, help="Limit to a single repository id.")
    parser.add_argument("--batch-size", type=int, default=500, help="Chunks per flush within one repository.")
    args = parser.parse_args()

    try:
        report = await run(dry_run=args.dry_run, only=args.only, batch_size=args.batch_size)
    finally:
        await close_postgres_connection()

    _print_report(report, dry_run=args.dry_run)
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
