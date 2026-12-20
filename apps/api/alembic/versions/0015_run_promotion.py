"""Add promoted_to_knowledge_at to runs and source_run_id to documents

Revision ID: 0015
Revises: 0014

`runs.promoted_to_knowledge_at`: records when a run was promoted to the knowledge base.
`documents.source_run_id`: links an ingested knowledge document back to the run it originated from.
Foreign key is SET NULL so deleting a run does not delete the curated knowledge base article.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("promoted_to_knowledge_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "documents",
        sa.Column(
            "source_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_documents_source_run_id", "documents", ["source_run_id"])


def downgrade() -> None:
    op.drop_index("ix_documents_source_run_id", table_name="documents")
    op.drop_column("documents", "source_run_id")
    op.drop_column("runs", "promoted_to_knowledge_at")
