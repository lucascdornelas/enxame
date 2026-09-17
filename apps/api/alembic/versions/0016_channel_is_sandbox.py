"""Add is_sandbox column to channels table

Revision ID: 0016
Revises: 0015

`channels.is_sandbox`: boolean flag indicating whether the channel is in sandbox/testing mode.
Outbound messages dispatched to a sandbox channel bypass external vendor HTTP APIs.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "channels",
        sa.Column(
            "is_sandbox",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("channels", "is_sandbox")
