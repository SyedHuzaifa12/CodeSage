"""Force a full re-chunk + re-embed of specific repositories (ADR-033 rollout).

``KnowledgeService.index_repository``'s file-level fast path skips
re-chunking any file whose content hash and embedding version are
unchanged (by design — see its own docstring) — it has no notion of
"the chunking *logic* itself changed", only "the file's bytes changed".
ADR-033 fixed a chunking-logic bug (trailing/gap content silently
dropped), so already-indexed repositories need a *forced* re-chunk to
actually pick up the fix; a normal re-index call is a no-op for them.

This script deletes every existing chunk (Postgres row + its
corresponding Qdrant point) for the given repositories' files, using the
exact same deletion pair the indexing pipeline itself already uses for a
changed file (``knowledge_db.delete_chunks_for_files`` +
``qdrant_store.delete_points_by_ids``) — not a bespoke DELETE statement —
so the operational step has the same safety properties as routine
indexing. With no existing chunks left, the pipeline's own fast path
naturally treats every file as "not up to date" and re-chunks it with
the fixed ``chunking.py``.

Read-only w.r.t. everything except ``knowledge_chunks``/Qdrant points
for the given repositories: no symbol/relationship/file metadata is
touched, no other repository is affected.

Usage (inside the codesage-backend container):
    python scripts/force_rechunk_repository.py <repository_id> [<repository_id> ...]
    python scripts/force_rechunk_repository.py --all-benchmark   # the 6 askai_accuracy_benchmark.json repos
"""
from __future__ import annotations

import asyncio
import sys
import uuid

sys.path.insert(0, "/app")

from app.db.postgres import get_session_factory
from app.db.qdrant import get_qdrant_client
from app.ingestion import repository as ingestion_db
from app.knowledge import qdrant_store
from app.knowledge import repository as knowledge_db
from app.knowledge.pipeline import run_knowledge_indexing_pipeline

_BENCHMARK_REPO_IDS = [
    "ae662315-da93-403e-a287-0df2e44e714d",  # cors
    "89ce2e21-a4fc-4a4f-8ee0-53a57c3024fa",  # currentcy_agent
    "64c26268-ea89-476c-90b9-d437c69436c8",  # multi_agent_project
    "bd8d1775-7a5b-4778-9f24-c8f0ad4f0755",  # multi_agent_customer_support
    "6f394c4a-63ac-4b29-a43b-6b5fe5164e8c",  # nodejs_microservices_example
    "5fd3919f-2f69-441f-a614-c2e2152ea88c",  # spam_email_filtering
]


async def force_rechunk(repository_id: uuid.UUID) -> None:
    session_factory = get_session_factory()
    qdrant_client = get_qdrant_client()

    async with session_factory() as session:
        files = await ingestion_db.list_files(session, repository_id)
        file_ids = [f.id for f in files]
        before_count = await knowledge_db.count_chunks(session, repository_id)

        old_ids = await knowledge_db.get_chunk_ids_for_files(session, file_ids)
        if old_ids:
            await knowledge_db.delete_chunks_for_files(session, file_ids)
            await qdrant_store.delete_points_by_ids(qdrant_client, old_ids)
        await session.commit()
        print(f"[{repository_id}] deleted {len(old_ids)} existing chunks (was {before_count} total) for {len(file_ids)} files")

    # Re-run the real indexing pipeline — with no existing chunks left,
    # every file's fast-path check misses and it re-chunks/re-embeds
    # using the fixed chunking.py.
    await run_knowledge_indexing_pipeline(repository_id)

    async with session_factory() as session:
        after_count = await knowledge_db.count_chunks(session, repository_id)
        print(f"[{repository_id}] re-indexed: {after_count} chunks now present")


async def main() -> None:
    args = sys.argv[1:]
    if args == ["--all-benchmark"]:
        repo_ids = [uuid.UUID(r) for r in _BENCHMARK_REPO_IDS]
    elif args:
        repo_ids = [uuid.UUID(a) for a in args]
    else:
        print(__doc__)
        sys.exit(1)

    for repository_id in repo_ids:
        await force_rechunk(repository_id)


if __name__ == "__main__":
    asyncio.run(main())
