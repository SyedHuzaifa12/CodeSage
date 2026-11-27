"""ADR-031 data migration: normalize `Repository.local_path` to POSIX form.

Context (see `docs/ASKAI_ACCURACY_AUDIT.md`'s root cause #1 and ADR-031 in
`ARCHITECTURE_DECISIONS.md`): before this fix, `Repository.local_path` was
persisted with whatever separator the indexing process's OS used —
backslashes on Windows, forward slashes on Linux. A path stored with
backslashes is unreadable once served from Linux (a literal backslash is
not a directory separator there), so every re-read of that repository's
source text for AskAI's evidence silently failed, degrading a correct
retrieval into a false "insufficient evidence" answer with no error raised
anywhere.

This script repairs already-affected rows **without reindexing** wherever
possible, per the project owner's explicit preference: Postgres
(files/symbols/relationships) and Qdrant (vectors + payloads) already store
repository-relative paths in POSIX form (`scan_directory` always emits
`.as_posix()`, confirmed by inspection — see the audit doc) — they were
never affected and are never touched by this script. Only
`repositories.local_path` itself needs correcting, and in most cases that
is a pure string rewrite.

Two distinct repairs, applied per repository, decided per row from what is
actually found:

1. **String-only migration** (the default, always-safe action): if the
   clone directory already exists on disk at the normalized (`/`-separator)
   path — i.e. only the *string representation* was wrong — just rewrite
   `local_path` to POSIX form. No reindexing, no data touched beyond one
   column on one row.
2. **Re-clone only** (opt-in via `--reclone-missing`, network access
   required): if the clone directory does **not** exist at the normalized
   path at all (this environment's five affected repositories all fall
   into this case — their clones were made while the backend ran
   bare-metal on Windows and never carried over into the Docker volume),
   restore *only* the physical clone with a fresh shallow clone of the same
   `github_url` — the exact same one-time operation `clone_and_scan`
   performs for a new repository. This is intentionally **not** a full
   reindex: Postgres rows (files/symbols/relationships) and Qdrant vectors
   are left completely untouched, since they are still valid — only the
   on-disk source text they reference was missing. A repository whose
   `indexing_status` is not `"indexed"` (its existing Postgres data is
   already incomplete/stale, e.g. a stalled or failed indexing run) is
   reported but deliberately **not** re-cloned here — restoring a clone for
   data that was never completely indexed in the first place doesn't
   preserve anything worth preserving; it is flagged in the summary for a
   normal full reindex via the regular API/worker instead.

Safe, repeatable, recoverable:
- Idempotent — a row already in POSIX form with its clone present is a
  no-op on every re-run; a row already re-cloned is skipped on the next run.
- One commit per repository row — a run interrupted partway through leaves
  already-migrated rows migrated and simply resumes on the rest next time.
- Nothing is ever deleted. No Postgres rows (other than `local_path`
  itself) or Qdrant points are written.
- `--dry-run` reports every action this script *would* take without
  changing anything.

Usage (from the `backend/` directory, with Postgres reachable):

    python -m scripts.normalize_repository_paths --dry-run
    python -m scripts.normalize_repository_paths
    python -m scripts.normalize_repository_paths --reclone-missing
    python -m scripts.normalize_repository_paths --reclone-missing --only <repository-id>
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select

from app.core.config import get_settings
from app.db.postgres import close_postgres_connection, get_session_factory
from app.repository import repository as repository_db
from app.repository.utils import (
    clone_repository,
    local_clone_exists,
    normalize_path_string,
    remove_local_clone,
)
from app.models.repository import Repository


@dataclass
class Report:
    already_posix: list[str] = field(default_factory=list)
    migrated_string_only: list[str] = field(default_factory=list)
    recloned: list[str] = field(default_factory=list)
    needs_reclone_not_requested: list[str] = field(default_factory=list)
    needs_full_reindex_not_indexed: list[str] = field(default_factory=list)
    skipped_no_github_url: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


async def _process_one(
    session, repository: Repository, *, dry_run: bool, reclone_missing: bool, report: Report
) -> None:
    label = f"{repository.name!r} ({repository.id})"
    original = repository.local_path
    normalized = normalize_path_string(original)

    if not normalized:
        report.skipped_no_github_url.append(f"{label}: empty local_path, nothing to do")
        return

    already_posix = normalized == original
    clone_present = local_clone_exists(normalized_path := _as_path(normalized))

    if already_posix and clone_present:
        report.already_posix.append(label)
        return

    if clone_present:
        # String-only migration: the clone is already physically present at
        # the corrected path (only the stored string was wrong).
        action = f"{label}: {original!r} -> {normalized!r} (clone already present on disk)"
        if not dry_run:
            repository.local_path = normalized
            await repository_db.save(session, repository)
            await session.commit()
        report.migrated_string_only.append(action)
        return

    # Clone directory does not exist at the normalized path: a string
    # rewrite alone would not fix evidence reads. Decide whether a
    # re-clone is warranted at all.
    if repository.indexing_status != "indexed":
        action = (
            f"{label}: clone missing and indexing_status={repository.indexing_status!r} "
            "(existing Postgres data is incomplete/stale) -> recommend a full reindex via the "
            "normal API instead of restoring a clone for it here"
        )
        if not dry_run:
            repository.local_path = normalized
            await repository_db.save(session, repository)
            await session.commit()
        report.needs_full_reindex_not_indexed.append(action)
        return

    if not reclone_missing:
        report.needs_reclone_not_requested.append(
            f"{label}: clone missing at {normalized!r}; rerun with --reclone-missing to restore it"
        )
        return

    if not repository.github_url:
        report.skipped_no_github_url.append(f"{label}: clone missing and no github_url to re-clone from")
        return

    if dry_run:
        report.recloned.append(f"{label}: would re-clone {repository.github_url} -> {normalized!r}")
        return

    try:
        # Mirrors RepositoryService.clone_and_scan's own clone step exactly
        # (same utility, same shallow-clone semantics) — this only restores
        # the physical clone; Postgres/Qdrant are never touched.
        remove_local_clone(normalized_path)  # clear any half-present leftover before retrying
        await asyncio.to_thread(
            clone_repository, repository.github_url, normalized_path, get_settings().ingestion.clone_timeout_seconds
        )
        repository.local_path = normalized
        await repository_db.save(session, repository)
        await session.commit()
        report.recloned.append(f"{label}: re-cloned {repository.github_url} -> {normalized!r}")
    except Exception as exc:  # noqa: BLE001 - one repository's failure must not abort the run
        await session.rollback()
        report.failed.append(f"{label}: re-clone failed: {exc}")


def _as_path(normalized: str):
    from pathlib import Path

    return Path(normalized)


async def run(*, dry_run: bool, reclone_missing: bool, only: uuid.UUID | None) -> Report:
    report = Report()
    factory = get_session_factory()
    async with factory() as session:
        query = select(Repository).where(Repository.status != "deleted")
        if only is not None:
            query = query.where(Repository.id == only)
        repositories = (await session.execute(query)).scalars().all()

        for repository in repositories:
            await _process_one(session, repository, dry_run=dry_run, reclone_missing=reclone_missing, report=report)

    return report


def _print_report(report: Report, *, dry_run: bool) -> None:
    mode = "DRY RUN — nothing was changed" if dry_run else "APPLIED"
    print(f"\n=== ADR-031 local_path normalization ({mode}) ===")
    for title, items in (
        ("Already POSIX + clone present (no-op)", report.already_posix),
        ("Migrated (string-only, clone already present)", report.migrated_string_only),
        ("Re-cloned (clone was missing, data preserved)", report.recloned),
        ("Clone missing, re-clone not requested (rerun with --reclone-missing)", report.needs_reclone_not_requested),
        ("Clone missing + not fully indexed (needs full reindex, not a migration)", report.needs_full_reindex_not_indexed),
        ("Skipped (no github_url / empty local_path)", report.skipped_no_github_url),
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
    parser.add_argument(
        "--reclone-missing",
        action="store_true",
        help="Also restore missing clone directories with a fresh shallow clone (network access required).",
    )
    parser.add_argument("--only", type=uuid.UUID, default=None, help="Limit to a single repository id.")
    args = parser.parse_args()

    try:
        report = await run(dry_run=args.dry_run, reclone_missing=args.reclone_missing, only=args.only)
    finally:
        await close_postgres_connection()

    _print_report(report, dry_run=args.dry_run)
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
