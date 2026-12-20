"""Add assigned_to column to threads table

Revision ID: 0017
Revises: 0016

`threads.assigned_to`: indicates whether the conversation is handled autonomously by an AI
agent ('agent') or handled directly by a human operator ('human').
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "threads",
        sa.Column(
            "assigned_to",
            sa.String(16),
            nullable=False,
            server_default="agent",
        ),
    )


def downgrade() -> None:
    op.drop_column("threads", "assigned_to")
