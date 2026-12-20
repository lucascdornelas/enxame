"""Workspace isolation for triggers, runs and run_steps

Revision ID: 0010
Revises: 0009

Adds `workspace_id` to `triggers`, `runs`, and `run_steps` tables,
with appropriate indexes and foreign key cascades to `workspaces.id`.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    # 1. triggers
    op.add_column(
        "triggers",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_triggers_workspace_id", "triggers", ["workspace_id"])

    # 2. runs
    op.add_column(
        "runs",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_runs_workspace_id", "runs", ["workspace_id"])
    op.create_index("ix_runs_workspace_agent", "runs", ["workspace_id", "agent_id"])

    # 3. run_steps
    op.add_column(
        "run_steps",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_run_steps_workspace_id", "run_steps", ["workspace_id"])


def downgrade() -> None:
    # 3. run_steps
    op.drop_index("ix_run_steps_workspace_id", table_name="run_steps")
    op.drop_column("run_steps", "workspace_id")

    # 2. runs
    op.drop_index("ix_runs_workspace_agent", table_name="runs")
    op.drop_index("ix_runs_workspace_id", table_name="runs")
    op.drop_column("runs", "workspace_id")

    # 1. triggers
    op.drop_index("ix_triggers_workspace_id", table_name="triggers")
    op.drop_column("triggers", "workspace_id")
