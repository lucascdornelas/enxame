"""Contact memories: persistent facts, preferences, and constraints per external contact.

Revision ID: 0013
Revises: 0012

Table ``contact_memories`` stores structured, episodic and semantic facts learned
about external contacts in a workspace, enabling personalized interactions across runs
and compliance with LGPD (total contact purge / right to be forgotten).

Foreign keys:
- ``workspace_id`` cascades on workspace deletion.
- ``channel_id`` is SET NULL so channel reconfiguration preserves contact memory.
- ``source_run_id`` is SET NULL so cleaning up old runs preserves learned facts.

Indexes:
- Composite index on ``(workspace_id, external_contact_id)`` for sub-millisecond retrieval
  scoped to the tenant.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "contact_memories",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
        sa.Column("external_contact_id", sa.String(128), nullable=False),
        sa.Column(
            "channel_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("channels.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("fact", sa.Text(), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column(
            "source_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_contact_memories_workspace_contact",
        "contact_memories",
        ["workspace_id", "external_contact_id"],
    )


def downgrade() -> None:
    op.drop_table("contact_memories")
