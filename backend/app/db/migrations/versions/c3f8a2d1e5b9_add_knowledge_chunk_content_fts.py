"""add knowledge_chunks.content and full-text search index over it

Revision ID: c3f8a2d1e5b9
Revises: a7c2e9b4d1f6
Create Date: 2026-11-27 00:00:00.000000

ADR-032. Lexical retrieval (ADR-017/ADR-003) has always been scoped to
symbol/file *metadata*, never raw source text — no table ever stored a
chunk's actual text, only its line range. That meant a literal string, an
error message, an API route, an env var name, or an identifier used only
inside a function body (never in its own symbol/file name) was invisible to
lexical search entirely, findable only if semantic search happened to
embed it well.

This migration adds ``knowledge_chunks.content`` (the chunk's own source
text, nullable — existing rows get it via the backfill script, see
``backend/scripts/backfill_chunk_content.py``) plus a generated,
indexed ``tsvector`` column over it for Postgres-native full-text search.

Tsvector (not trigram-on-content) is deliberate here: this needs
word/identifier-level matching over chunk bodies that can run to
thousands of characters (``getUserById``, ``DATABASE_URL``,
``"invalid token"``), where a GIN trigram index's substring-scoring cost
scales much worse with input size than metadata's short symbol/file
names already covered by ``6a9b1b3f14a7`` — tsvector's tokenization is
exactly "word-ish chunks", which is what identifiers/strings/routes/env
vars/comments all are. The ``simple`` text-search configuration is used
rather than ``english`` deliberately: ``english``'s stemmer and stopword
list are tuned for prose and would mangle or drop exactly the tokens this
is for (e.g. stemming ``getUserById``-style identifiers, or discarding a
short token that happens to collide with an English stopword like
``is``/``as``). A generated ``STORED`` column (not an expression index)
so ``ts_rank``/`@@`` queries in ``app/retrieval/repository.py`` can
reference ``content_tsv`` directly and the planner can use the GIN index
without having to match a query-time expression verbatim.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c3f8a2d1e5b9'
down_revision: Union[str, Sequence[str], None] = 'a7c2e9b4d1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TABLE knowledge_chunks ADD COLUMN content TEXT")
    op.execute(
        "ALTER TABLE knowledge_chunks "
        "ADD COLUMN content_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('simple', coalesce(content, ''))) STORED"
    )
    op.execute("CREATE INDEX ix_knowledge_chunks_content_tsv ON knowledge_chunks USING gin (content_tsv)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_content_tsv")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN IF EXISTS content_tsv")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN IF EXISTS content")
