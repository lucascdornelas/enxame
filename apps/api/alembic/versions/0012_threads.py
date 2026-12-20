"""Threads and thread messages: the conversation a channel carries

Revision ID: 0012
Revises: 0011

Two tables, and the constraints on them are the interesting part.

``uq_thread_messages_channel_message`` on ``(channel_id, external_message_id)`` is the
deduplication key the whole ingress rests on. Every vendor redelivers — Meta on any response
it does not like, Zendesk up to five times — and without this the second copy of one message
starts a second agent run against the same customer. It is a database constraint rather than
a check in the route because a redelivery arriving while the first is still in flight beats
any ``SELECT``, and that simultaneous resend is the normal case, not an edge one. The key is
scoped to the channel, not globally: ``wamid`` and Telegram's ``update_id`` are only unique
per account.

``uq_threads_channel_contact`` on ``(channel_id, external_contact_id)`` is what makes a thread
findable at all — one conversation per contact per channel, so the second message from a
number joins the first rather than starting a fresh history the agent cannot see.

``workspace_id`` is on both tables even though it is derivable through ``channels``. That is
denormalisation on purpose: every tenant-scoped query filters on the column directly, and a
row that needs a join to prove which tenant owns it is one forgotten join away from an
isolation bug.

The foreign keys deliberately disagree about deletion. ``thread_id`` and ``channel_id``
cascade — a deleted channel takes the conversations that only existed inside it. ``run_id``
is ``SET NULL``, because deleting a run must not delete what the customer said; the message is
the record of the conversation, the run is only what we did about it.

Indexes are the covered-prefix minimum. There is no separate index on ``threads.channel_id``,
``thread_messages.channel_id`` or ``thread_messages.thread_id``: each is the leading column of
a unique constraint or composite index already declared here, and PostgreSQL serves those
lookups from it. Every extra B-tree is written on every inbound message.

``downgrade()`` drops every conversation the platform has ever had. There is no partial
version of this: the messages live nowhere else.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

DEFAULT_WORKSPACE_ID = "00000000-0000-0000-0000-000000000001"


def upgrade() -> None:
    op.create_table(
        "threads",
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
            "channel_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_contact_id", sa.String(128), nullable=False),
        sa.Column("contact_metadata", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column(
            "last_message_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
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
    op.create_index("ix_threads_workspace_id", "threads", ["workspace_id"])
    op.create_index("ix_threads_channel_id", "threads", ["channel_id"])
    op.create_index("ix_threads_external_contact_id", "threads", ["external_contact_id"])
    op.create_unique_constraint(
        "uq_threads_channel_contact", "threads", ["channel_id", "external_contact_id"]
    )

    # 2. thread_messages
    op.create_table(
        "thread_messages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "thread_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("threads.id", ondelete="CASCADE"),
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
            "channel_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("external_message_id", sa.String(256), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("media_urls", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_thread_messages_thread_id", "thread_messages", ["thread_id"])
    op.create_index("ix_thread_messages_channel_id", "thread_messages", ["channel_id"])
    op.create_index("ix_thread_messages_workspace_id", "thread_messages", ["workspace_id"])
    op.create_index(
        "ix_thread_messages_thread_created", "thread_messages", ["thread_id", "created_at"]
    )
    op.create_unique_constraint(
        "uq_thread_messages_channel_message",
        "thread_messages",
        ["channel_id", "external_message_id"],
    )


def downgrade() -> None:
    op.drop_table("thread_messages")
    op.drop_table("threads")
