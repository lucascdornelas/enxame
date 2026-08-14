"""Phase 4 governance: the monthly ceiling (§5.5)

Revision ID: 0005
Revises: 0004

Three columns on ``agents``.

**``monthly_cap_cents`` is nullable, and null means no ceiling.** Not zero: zero is a
legitimate ceiling meaning "this agent must not spend", and a default of zero would pause
every existing agent on its next run. ``NUMERIC(12,4)`` to match ``runs.cost_cents``, which
is what it is compared against — a ceiling held in a float would drift away from the sum it
is checked against by an amount that grows with how busy the month was.

**The two ``YYYY-MM`` marks are state, not statistics.** ``cap_warned_month`` is what keeps
the 80% warning to once a month rather than once a run — the band between 80% and 100% is
where a busy month mostly lives, and a warning that fires forty times is one nobody reads.
``cap_override_month`` is what makes ``POST /agents/{id}/resume`` mean anything: the month's
spend does not go down when an agent is resumed, so without a mark the next run finds the
same excess and pauses it again. Both are text rather than dates because the granularity
*is* the month, and comparing ``YYYY-MM`` needs no timezone.

**No column for a cancellation handle**, although the first draft of this migration had one.
``POST /runs/{id}/cancel`` revokes by task id, and the task is published *named after the
run* (``routes.agents.enqueue_run``) — so the handle is the row's own primary key. A column
would have been a copy of it, written in a second statement, leaving a window where the run
exists and its handle does not: exactly the window somebody presses cancel in.

``agents.status`` gains ``archived`` in this phase and needs no migration for it: the column
is ``String(16)`` with no ``CHECK``, and the word fits. Recorded here because its absence
from this file is the kind of thing that reads as an omission.

The downgrade drops all three. The two marks are recoverable — the next run recomputes them —
and the ceiling is not: it is an operator's decision and there is nowhere else to keep it.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("monthly_cap_cents", sa.Numeric(12, 4)))
    op.add_column("agents", sa.Column("cap_warned_month", sa.String(7)))
    op.add_column("agents", sa.Column("cap_override_month", sa.String(7)))


def downgrade() -> None:
    op.drop_column("agents", "cap_override_month")
    op.drop_column("agents", "cap_warned_month")
    op.drop_column("agents", "monthly_cap_cents")
