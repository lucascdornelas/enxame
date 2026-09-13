"""Workspaces: tenant isolation and multi-tenancy foundation

Revision ID: 0007
Revises: 0006

Creates the `workspaces` table and seeds the immutable `default` workspace with UUID
`00000000-0000-0000-0000-000000000001` so existing single-tenant deployments transition
seamlessly without manual intervention.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"
DEFAULT_WORKSPACE_SLUG = "default"


def upgrade() -> None:
    op.create_table(
        "workspaces",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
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
    op.create_index("ix_workspaces_slug", "workspaces", ["slug"])

    # Seed the default workspace for backwards compatibility
    op.execute(
        f"INSERT INTO workspaces (id, slug, name, status) "
        f"VALUES ('{DEFAULT_WORKSPACE_ID}', '{DEFAULT_WORKSPACE_SLUG}', 'Default Workspace', 'active') "
        f"ON CONFLICT (id) DO NOTHING;"
    )


def downgrade() -> None:
    op.drop_index("ix_workspaces_slug", table_name="workspaces")
    op.drop_table("workspaces")
