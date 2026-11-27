"""add conversation_id grouping and resolved_question to conversations

Revision ID: d8b3f6a1c9e4
Revises: c3f8a2d1e5b9
Create Date: 2026-11-27 00:00:00.000000

ADR-036. Genuine multi-turn conversation memory. Before this migration, the
``conversations`` table (write-only since Sprint 5 — see
``app/ai/memory/conversation.py``) had no way to group a sequence of turns
into one conversation: every row only ever carried ``repository_id``, so
there was no way to scope "the last N turns" to a specific back-and-forth
without accidentally pulling in a *different* conversation about the same
repository (a correctness/isolation bug if history were ever read back, which
is exactly what this sprint now does).

``conversation_id`` (nullable, UUID, no default): the AI Engine service now
generates one per conversation and returns it in the ``/ask`` response; the
caller echoes it back on follow-up turns. Left nullable (not backfilled) on
purpose — every row written before this migration has no concept of a
conversation grouping, and inventing one post-hoc (e.g. one id per existing
repository) would silently and incorrectly imply those historical rows were
part of one continuous conversation, which is not true. A ``NULL`` row is
simply never eligible to be loaded as "history" for any conversation (every
history read filters ``conversation_id = :id``, so ``NULL`` never matches a
real id) — existing analytics on ``repository_id``/``intent``/
``verification_status``/``total_latency_ms`` are completely unaffected.

``resolved_question`` (nullable TEXT): the standalone, referent-resolved form
of ``question`` used for retrieval on a follow-up turn where it differs from
the raw question (e.g. "What about the other one?" ->
"What LLM model does the academic_websearch_agent use?"). Null whenever no
rewrite was needed (the common case: first turn, or a question that already
stands alone) — the raw ``question`` already is the standalone form in that
case, so nothing to duplicate.

The composite index on ``(repository_id, conversation_id, created_at)``
supports the exact query the new history-loading path runs: "the last N
turns for this repository AND this conversation, ordered by recency" — both
columns are an explicit ``WHERE``, never an implicit scope, matching this
project's established repository-isolation convention (every query in
``app/retrieval/repository.py`` filters ``repository_id`` the same way).

Raw DDL (``op.execute``) throughout, per this project's established
migration convention for this already-existing table (see
``b4bca69510a2``'s docstring).
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd8b3f6a1c9e4'
down_revision: Union[str, Sequence[str], None] = 'c3f8a2d1e5b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TABLE conversations ADD COLUMN conversation_id UUID")
    op.execute("ALTER TABLE conversations ADD COLUMN resolved_question TEXT")
    op.execute(
        "CREATE INDEX ix_conversations_repository_conversation_created "
        "ON conversations (repository_id, conversation_id, created_at)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_conversations_repository_conversation_created")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS resolved_question")
    op.execute("ALTER TABLE conversations DROP COLUMN IF EXISTS conversation_id")
