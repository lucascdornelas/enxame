"""Add architect_sessions table

Revision ID: 0019
Revises: 0018

Creates `architect_sessions`: a design-time conversation with the Solution Architect and
its live Blueprint draft (§ADR-0002). Scoped to a workspace like every other table in this
schema, with `user_id` as the one deliberate exception to how authorship is normally
enforced here: it is `SET NULL` rather than `CASCADE`, because a session belongs to the
workspace it was designing for, not to the person who happened to start it — the draft is
still worth reopening after they leave.

`messages` carries the whole turn history as JSONB, read and rewritten as one array on
every chat turn; nothing ever queries a single message by id.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "architect_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("messages", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("draft_yaml", sa.Text(), nullable=True),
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
    op.create_index("ix_architect_sessions_workspace_id", "architect_sessions", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_architect_sessions_workspace_id", table_name="architect_sessions")
    op.drop_table("architect_sessions")
