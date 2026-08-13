"""Phase 2 triggers, and the run columns triggers write

Revision ID: 0002
Revises: 0001

The first migration in this base to alter an existing table, which is why the ``downgrade``
below is written to be run rather than to be read: every column added is dropped, and every
index and constraint created is named so it can be.

Two departures from spec §4.4, both deliberate. ``type`` is text with a ``CHECK`` instead of
a ``trigger_type`` enum, and ``on_status`` is ``TEXT[]`` instead of ``run_status[]``: Phase 1
stored ``runs.status`` as a plain string, so the enum would leave one vocabulary spelled two
ways in one schema and would demand an ``ALTER TYPE`` — which cannot run inside a
transaction on older PostgreSQL — every time a status is added. The ``CHECK`` gives the same
integrity guarantee in the same place.

The conditional constraints per type are stated here *and* as validators on
``domain.models.Trigger``. Not redundancy: this half holds against any writer, including a
``psql`` session and a future seed script; the other half is the sentence an operator reads
in a 422.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Spelled out rather than derived from ``RunStatus``: a migration is a statement about the
# schema at a point in time, and importing the enum would make an already-applied migration
# change meaning the day a member is added to it.
RUN_STATUSES = ("pending", "running", "succeeded", "failed", "exhausted", "cancelled")
TRIGGER_TYPES = ("cron", "webhook", "manual", "agent_completion")


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.create_table(
        "triggers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cron_expression", sa.Text),
        sa.Column("timezone", sa.Text),
        sa.Column("webhook_token", sa.Text, unique=True),
        sa.Column(
            "source_agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
        ),
        sa.Column("on_status", postgresql.ARRAY(sa.Text)),
        sa.Column("input_template", sa.Text, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("next_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint(f"type IN ({_quoted(TRIGGER_TYPES)})", name="ck_triggers_type"),
        # One constraint per type rather than one compound expression: a rejected INSERT
        # reports the constraint by name, and "ck_triggers_cron_fields" is an answer while
        # "ck_triggers_valid" is a starting point for an investigation.
        sa.CheckConstraint(
            "type <> 'cron' OR (cron_expression IS NOT NULL AND timezone IS NOT NULL)",
            name="ck_triggers_cron_fields",
        ),
        sa.CheckConstraint(
            "type <> 'webhook' OR webhook_token IS NOT NULL",
            name="ck_triggers_webhook_token",
        ),
        sa.CheckConstraint(
            "type <> 'agent_completion' OR "
            "(source_agent_id IS NOT NULL AND on_status IS NOT NULL AND "
            "array_length(on_status, 1) > 0)",
            name="ck_triggers_completion_fields",
        ),
        # ``<@`` reads "is contained by": every element of on_status has to be a known run
        # status. A NULL array passes, which is right — only agent_completion requires one,
        # and the constraint above is what requires it.
        sa.CheckConstraint(
            f"on_status IS NULL OR on_status <@ ARRAY[{_quoted(RUN_STATUSES)}]::text[]",
            name="ck_triggers_on_status_members",
        ),
    )
    # Partial, and both halves matter: the tick task selects on exactly
    # ``type='cron' AND enabled AND next_run_at <= now()``, and every other trigger in the
    # table is a row this index never has to carry.
    op.execute(
        "CREATE INDEX idx_triggers_due ON triggers (next_run_at) WHERE type = 'cron' AND enabled"
    )

    op.add_column(
        "runs",
        sa.Column(
            "trigger_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("triggers.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("runs", sa.Column("idempotency_key", sa.Text))
    op.add_column(
        "runs",
        sa.Column(
            "parent_run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("runs", sa.Column("chain_depth", sa.Integer, nullable=False, server_default="0"))
    # The whole of the idempotency guarantee. Partial so that the runs with no key — every
    # manual one — are exempt instead of colliding with each other on ``(NULL, NULL)``;
    # PostgreSQL would in fact allow those duplicates, since NULLs do not compare equal, but
    # the predicate says the intent rather than relying on that.
    op.execute(
        "CREATE UNIQUE INDEX idx_runs_idempotency ON runs (trigger_id, idempotency_key) "
        "WHERE idempotency_key IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("idx_runs_idempotency", table_name="runs")
    op.drop_column("runs", "chain_depth")
    op.drop_column("runs", "parent_run_id")
    op.drop_column("runs", "idempotency_key")
    # Dropped before the table it references, or the foreign key would refuse.
    op.drop_column("runs", "trigger_id")
    op.drop_index("idx_triggers_due", table_name="triggers")
    op.drop_table("triggers")
