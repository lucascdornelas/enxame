"""Phase 3 knowledge: bases, documents and one chunk table per embedding dimension

Revision ID: 0003
Revises: 0002

``CREATE EXTENSION vector`` comes first and is the reason this migration can fail on a
database the compose file did not build: the image carries pgvector
(``pgvector/pgvector:pg16``), but an extension is per-database and nothing had created it
yet. ``IF NOT EXISTS`` so re-running against a database where it is already present is not
an error — a deployment may have created it by hand before this migration existed.

**One table per dimension** (§4.5, D10). pgvector fixes the dimension on the column, and an
HNSW index cannot be built over a column whose width varies — so a single ``chunks`` table
would mean either one dimension for the whole deployment or no index at all, and the index
is the entire reason for using pgvector rather than an array of floats. The three are
generated from one template below: they differ in exactly one number, and three
hand-written copies are three places for a later column to reach two of them.

``chunks_768`` has no embedding model behind it in this phase. Created anyway because the
template makes it free, and because the alternative is a migration every time a model of a
new width is added — a schema change to register a value that this schema already
constrains.

Two departures from §4.5, both following Phase 2's precedent. ``document_status`` is text
with a ``CHECK`` rather than a PostgreSQL enum, for the reason migration 0002 gives about
``trigger_type``: an enum would leave a vocabulary spelled two ways in one schema and would
demand an ``ALTER TYPE`` — which cannot run inside a transaction on older PostgreSQL — every
time a member is added. And ``embedding_dim`` carries a ``CHECK`` of its own, which the spec
does not ask for: it is the value every reader resolves a *table name* from, so a row
holding a number with no table behind it would surface as a missing relation from inside a
query rather than as a rejected write.
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Spelled out rather than imported from ``db.models``, for the reason migration 0002 gives:
# a migration is a statement about the schema at one point in time, and importing the
# constant would make an already-applied migration change meaning the day it is edited.
EMBEDDING_DIMS = (384, 768, 1536)
DOCUMENT_STATUSES = ("pending", "processing", "ready", "failed")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "knowledge_bases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text, nullable=False, unique=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("embedding_provider", sa.String(32), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("embedding_dim", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        # The one constraint §4.5 does not name. ``embedding_dim`` is what every reader
        # resolves ``chunks_<dim>`` from, so an unconstrained value is a row that produces
        # "relation does not exist" from inside a search rather than a refusal at the write.
        sa.CheckConstraint(
            f"embedding_dim IN ({', '.join(str(dim) for dim in EMBEDDING_DIMS)})",
            name="ck_knowledge_bases_embedding_dim",
        ),
    )

    op.create_table(
        "agent_knowledge_bases",
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        # ``RESTRICT``, like ``agent_tools`` on the tool: deleting a base an agent still
        # lists would strip a capability from it in silence, and the agent would go on
        # describing a search it can no longer perform.
        sa.Column(
            "knowledge_base_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("knowledge_bases.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )

    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "knowledge_base_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.Text, nullable=False),
        sa.Column("content_type", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("storage_path", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("error", sa.Text),
        sa.Column("chunk_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint(f"status IN ({_quoted(DOCUMENT_STATUSES)})", name="ck_documents_status"),
    )
    # Every read of this table is "the documents of this base", and ingestion writes a status
    # per document while a listing is open.
    op.create_index("idx_documents_base", "documents", ["knowledge_base_id"])

    for dim in EMBEDDING_DIMS:
        op.create_table(
            f"chunks_{dim}",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "document_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("documents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("ordinal", sa.Integer, nullable=False),
            sa.Column("content", sa.Text, nullable=False),
            sa.Column("token_count", sa.Integer, nullable=False),
            sa.Column("embedding", Vector(dim), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            # Reprocessing a document deletes its chunks and writes them again; the pair is
            # what makes a half-finished reprocess collide instead of duplicating a chunk.
            sa.UniqueConstraint("document_id", "ordinal", name=f"uq_chunks_{dim}_ordinal"),
        )
        # ``vector_cosine_ops`` and not L2: §5.4.2 ranks by cosine distance, and an index
        # built for the wrong operator class is simply not used — the search still answers,
        # correctly and by sequential scan, which is the failure that hides longest.
        op.execute(
            f"CREATE INDEX idx_chunks_{dim}_embedding ON chunks_{dim} "
            f"USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade() -> None:
    for dim in EMBEDDING_DIMS:
        op.drop_index(f"idx_chunks_{dim}_embedding", table_name=f"chunks_{dim}")
        op.drop_table(f"chunks_{dim}")
    op.drop_index("idx_documents_base", table_name="documents")
    op.drop_table("documents")
    op.drop_table("agent_knowledge_bases")
    op.drop_table("knowledge_bases")
    # The extension is deliberately **not** dropped. It is database-wide rather than owned by
    # this migration: another schema may be using it, a deployment may have created it before
    # this migration existed, and dropping it would take every vector column in the database
    # with it. Leaving it costs nothing — an unused extension is a catalogue row.
