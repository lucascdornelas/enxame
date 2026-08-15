"""Phase 5 delegation: which agents a coordinator may delegate to (§4.3, F5.1)

Revision ID: 0006
Revises: 0005

One table, and every constraint on it is load-bearing.

**The primary key is the pair.** An agent is a subagent of a coordinator once, not once per
alias — two aliases for the same subagent would put two tools with the same destination in
front of the model, and the choice between them is a coin flip dressed as a decision.

**``UNIQUE (coordinator_id, alias)``** because the alias is what the synthetic tool is named
after: ``delegate_to_<alias>``. Two rows sharing one alias under one coordinator would bind
two tools of the same name to one model, and the call resolves to whichever the library
reached first — the same hazard ``RESERVED_TOOL_NAMES`` exists to prevent from the other side.

**``CHECK (coordinator_id <> subagent_id)``** stops the shortest possible loop at the database.
Depth is capped at 1 in the registration route, which makes longer cycles impossible by
construction; this is the one case that would survive a bug in that check.

**``subagent_id`` is ``ON DELETE RESTRICT``, and ``coordinator_id`` is ``ON DELETE CASCADE``.**
The asymmetry is the whole point: deleting a coordinator should take its delegation
configuration with it, because that configuration is a property of the coordinator. Deleting
an agent that another agent delegates *to* is a different act — it silently strips a capability
from a coordinator that still lists it, which is exactly the failure ``tool_in_use`` was
written to refuse. The route turns the ``IntegrityError`` into a 409 naming it.

``task_hint`` is ``NOT NULL`` because it is what the coordinator reads when deciding whether to
delegate. It does for delegation what ``description`` does for a tool, and an empty one is a
tool the model has no basis for calling.

The downgrade drops the table. Nothing else references it, and the configuration is an
operator's decision with nowhere else to live — a downgrade loses it, which is what a
downgrade of a feature means.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_subagents",
        sa.Column(
            "coordinator_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subagent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("task_hint", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("coordinator_id", "subagent_id"),
        sa.UniqueConstraint("coordinator_id", "alias", name="uq_agent_subagents_alias"),
        sa.CheckConstraint("coordinator_id <> subagent_id", name="ck_agent_subagents_not_self"),
    )


def downgrade() -> None:
    op.drop_table("agent_subagents")
