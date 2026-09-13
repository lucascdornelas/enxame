"""Workspace isolation for knowledge bases, documents, and vector chunks

Revision ID: 0009
Revises: 0008

Adds `workspace_id` to `knowledge_bases`, `agent_knowledge_bases`, `documents`,
and vector chunk tables (`chunks_384`, `chunks_768`, `chunks_1536`), with scoped
unique constraint on `(workspace_id, name)` for knowledge bases.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"
CHUNK_DIMS = (384, 768, 1536)


def upgrade() -> None:
    # 1. knowledge_bases
    op.add_column(
        "knowledge_bases",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_knowledge_bases_workspace_id", "knowledge_bases", ["workspace_id"])
    op.drop_constraint("knowledge_bases_name_key", "knowledge_bases", type_="unique")
    op.create_unique_constraint(
        "uq_knowledge_bases_workspace_name", "knowledge_bases", ["workspace_id", "name"]
    )

    # 2. agent_knowledge_bases
    op.add_column(
        "agent_knowledge_bases",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index(
        "ix_agent_knowledge_bases_workspace_id", "agent_knowledge_bases", ["workspace_id"]
    )

    # 3. documents
    op.add_column(
        "documents",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
            server_default=DEFAULT_WORKSPACE_ID,
        ),
    )
    op.create_index("ix_documents_workspace_id", "documents", ["workspace_id"])
    op.create_index("ix_documents_workspace_kb", "documents", ["workspace_id", "knowledge_base_id"])

    # 4. chunks tables
    for dim in CHUNK_DIMS:
        table_name = f"chunks_{dim}"
        op.add_column(
            table_name,
            sa.Column(
                "workspace_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
                nullable=False,
                server_default=DEFAULT_WORKSPACE_ID,
            ),
        )
        op.create_index(f"ix_{table_name}_workspace_id", table_name, ["workspace_id"])
        op.create_index(
            f"ix_{table_name}_workspace_doc", table_name, ["workspace_id", "document_id"]
        )


def downgrade() -> None:
    # 4. chunks tables
    for dim in CHUNK_DIMS:
        table_name = f"chunks_{dim}"
        op.drop_index(f"ix_{table_name}_workspace_doc", table_name=table_name)
        op.drop_index(f"ix_{table_name}_workspace_id", table_name=table_name)
        op.drop_column(table_name, "workspace_id")

    # 3. documents
    op.drop_index("ix_documents_workspace_kb", table_name="documents")
    op.drop_index("ix_documents_workspace_id", table_name="documents")
    op.drop_column("documents", "workspace_id")

    # 2. agent_knowledge_bases
    op.drop_index("ix_agent_knowledge_bases_workspace_id", table_name="agent_knowledge_bases")
    op.drop_column("agent_knowledge_bases", "workspace_id")

    # 1. knowledge_bases
    op.drop_constraint("uq_knowledge_bases_workspace_name", "knowledge_bases", type_="unique")
    op.create_unique_constraint("knowledge_bases_name_key", "knowledge_bases", ["name"])
    op.drop_index("ix_knowledge_bases_workspace_id", table_name="knowledge_bases")
    op.drop_column("knowledge_bases", "workspace_id")
