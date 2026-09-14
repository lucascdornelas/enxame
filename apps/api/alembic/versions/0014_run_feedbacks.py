"""Run feedbacks: human-in-the-loop evaluation and correction for runs

Revision ID: 0014
Revises: 0013

This table records human evaluation (positive/negative), optional corrected outputs
(the ideal response), and operator audit notes.

`uq_run_feedbacks_run_id` ensures at most one feedback row per run, allowing idempotent
updates when an operator re-evaluates a run.
`workspace_id` is stored directly on the row to enforce tenant isolation.
Foreign key to `runs.id` cascades on deletion: if a run is deleted, its feedback is removed.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "run_feedbacks",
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
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(16), nullable=False),
        sa.Column("corrected_output", sa.Text(), nullable=True),
        sa.Column("operator_notes", sa.Text(), nullable=True),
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
        sa.CheckConstraint("rating IN ('positive', 'negative')", name="ck_run_feedbacks_rating"),
    )
    op.create_index("ix_run_feedbacks_workspace_id", "run_feedbacks", ["workspace_id"])
    op.create_index("ix_run_feedbacks_run_id", "run_feedbacks", ["run_id"])
    op.create_unique_constraint("uq_run_feedbacks_run_id", "run_feedbacks", ["run_id"])


def downgrade() -> None:
    op.drop_table("run_feedbacks")
