"""Workspace isolation for tools, agents and links

Revision ID: 0008
Revises: 0007

Adds `workspace_id` to `tools`, `agents`, `agent_tools` and `agent_subagents` tables,
scoped unique constraints on `(workspace_id, name)`, and sets server_default to the
default workspace UUID.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    # 1. tools
    op.add_column(
        "tools",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_tools_workspace_id", "tools", ["workspace_id"])
    op.drop_constraint("tools_name_key", "tools", type_="unique")
    op.create_unique_constraint("uq_tools_workspace_name", "tools", ["workspace_id", "name"])

    # 2. agents
    op.add_column(
        "agents",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_agents_workspace_id", "agents", ["workspace_id"])
    op.drop_constraint("agents_name_key", "agents", type_="unique")
    op.create_unique_constraint("uq_agents_workspace_name", "agents", ["workspace_id", "name"])

    # 3. agent_tools
    op.add_column(
        "agent_tools",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_agent_tools_workspace_id", "agent_tools", ["workspace_id"])

    # 4. agent_subagents
    op.add_column(
        "agent_subagents",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_agent_subagents_workspace_id", "agent_subagents", ["workspace_id"])


def downgrade() -> None:
    # 4. agent_subagents
    op.drop_index("ix_agent_subagents_workspace_id", table_name="agent_subagents")
    op.drop_column("agent_subagents", "workspace_id")

    # 3. agent_tools
    op.drop_index("ix_agent_tools_workspace_id", table_name="agent_tools")
    op.drop_column("agent_tools", "workspace_id")

    # 2. agents
    op.drop_constraint("uq_agents_workspace_name", "agents", type_="unique")
    op.create_unique_constraint("agents_name_key", "agents", ["name"])
    op.drop_index("ix_agents_workspace_id", table_name="agents")
    op.drop_column("agents", "workspace_id")

    # 1. tools
    op.drop_constraint("uq_tools_workspace_name", "tools", type_="unique")
    op.create_unique_constraint("tools_name_key", "tools", ["name"])
    op.drop_index("ix_tools_workspace_id", table_name="tools")
    op.drop_column("tools", "workspace_id")
