"""Phase 3 memory: the four agent columns §4.3 declares and §5.3 writes

Revision ID: 0004
Revises: 0003

Four columns on a table that already exists, and the only one with a subtlety is
``memory_summary_runs``.

**It is a lock, not a statistic.** The summariser reads the agent, asks a model for a new
summary, and writes it back — seconds later, from a worker, while other runs of the same
agent may be finishing. The write is conditional on this number being what it was when the
summary was read, so of two summarisers that overlap exactly one lands and the loser retries
against the version that won. Without it the later write silently replaces a summary built
from more runs than its own, and nothing anywhere reports the loss.

``NOT NULL DEFAULT`` on both flags rather than nullable columns: every existing row gets the
behaviour the design specifies for a new agent (memory on, nothing learned yet), and no
reader has to decide what ``NULL`` means. ``memory_summary`` and ``memory_updated_at`` are
nullable because "no summary yet" is a real state and an empty string is not the same fact.

The downgrade drops the columns, which loses every stored summary. That is the honest
behaviour: there is nowhere else to put them, and a downgrade that silently kept a column the
code no longer writes would leave the next upgrade re-adding one with stale content.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("memory_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
    )
    op.add_column("agents", sa.Column("memory_summary", sa.Text))
    op.add_column(
        "agents",
        sa.Column("memory_summary_runs", sa.Integer, nullable=False, server_default="0"),
    )
    op.add_column("agents", sa.Column("memory_updated_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("agents", "memory_updated_at")
    op.drop_column("agents", "memory_summary_runs")
    op.drop_column("agents", "memory_summary")
    op.drop_column("agents", "memory_enabled")
