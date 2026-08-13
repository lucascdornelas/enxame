"""Agents triggering agents: the graph of ``agent_completion`` links, and its cycles.

A cycle here is **not** an error. An agent that reprocesses until a validation passes is a
deliberate loop and a useful one, so the design says the registration warns rather than
refuses (§5.2.1). What it requires instead is that no loop is unbounded, and in this phase
``MAX_CHAIN_DEPTH`` is the *only* thing providing that — the agent's monthly cost ceiling,
which the design treats as the final barrier, is Phase 4 and does not exist yet.

So the warning is load-bearing, not decorative: it is the moment an operator finds out they
have built a loop, while they are still looking at the form that built it.

The whole graph is read into memory to answer the question. That is deliberate rather than
lazy: the table holds one row per registered link, which is a number an operator types by
hand, and a recursive CTE would be a harder thing to read for a walk over a few dozen edges.

Below the divider is the firing itself, and three decisions worth reading before changing it.

**It runs outside the critical path (invariant I4).** ``fire_completion_triggers`` is its own
Celery task, published *after* the run's terminal state is written. It cannot live in
``RunExecutor``'s ``finally``: that block exists to guarantee no run is left ``running``
(I3), and hanging a trigger query plus N enqueues off it would make that guarantee depend on
chaining working.

**The depth guard stops the chain without failing the run.** A run that reaches
``MAX_CHAIN_DEPTH`` finished perfectly well; what did not happen is the *next* link. So the
run stays as it was and a note is written on it saying the chain stopped — recorded on the
timeline rather than only in a log, because the timeline is where somebody asking "why did
the pipeline stop?" is already looking.

**A redelivered task must not double the pipeline.** ``task_acks_late`` means this task comes
back if its worker dies, and a second delivery would create a second link per trigger. The
unique index that already exists for webhooks serves without anything new: **the key is the
source run's id**, so one (trigger, source run) pair produces one link however many times the
task is delivered. This is not in the design, and it is the difference between a pipeline
that is reliable and one that duplicates work whenever a worker is killed at the wrong
moment.
"""

from __future__ import annotations

import uuid
from collections import deque
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.models import AgentRow, RunRow, TriggerRow
from enxame.db.repositories import RunRepository, TriggerRepository
from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import RunStatus, TriggerType
from enxame.services.trigger_firing import PausedAgent, Publisher, fire

logger = structlog.get_logger(__name__)

# Recorded on the *source* run when the chain stops at the depth limit. Named by the design
# (§5.6) and deliberately not a run status: the run succeeded, and only the link after it did
# not happen.
CHAIN_DEPTH_EXCEEDED = "chain_depth_exceeded"

# The statuses a run can be in when this task looks at it. Anything else means the task was
# delivered before the terminal write landed, which the ordering makes impossible — but a
# redelivery arriving during a *retry* of the run could see ``running``, and chaining off a
# run that has not finished would hand the next agent an output that does not exist yet.
TERMINAL_STATUSES = frozenset(
    {
        str(RunStatus.SUCCEEDED),
        str(RunStatus.FAILED),
        str(RunStatus.EXHAUSTED),
        str(RunStatus.CANCELLED),
    }
)


async def _edges(session: AsyncSession) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Every registered link, as ``(source agent, target agent)``.

    Disabled triggers are included. A link switched off is still a link somebody intends to
    switch on, and warning about the cycle only after it has been enabled would put the
    warning where nobody is looking.
    """
    result = await session.execute(
        select(TriggerRow.source_agent_id, TriggerRow.agent_id).where(
            TriggerRow.type == str(TriggerType.AGENT_COMPLETION),
            TriggerRow.source_agent_id.is_not(None),
        )
    )
    return [(source, target) for source, target in result if source is not None]


async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Agent names for the warning's sentence, because a path of UUIDs explains nothing."""
    if not ids:
        return {}
    result = await session.execute(select(AgentRow.id, AgentRow.name).where(AgentRow.id.in_(ids)))
    # A comprehension and not ``dict(result)``. A SQLAlchemy ``Result`` has a ``keys()``
    # method, so ``dict()`` takes its mapping path rather than its iterable one and fails
    # with ``'ChunkedIteratorResult' object is not subscriptable`` — a message that names
    # nothing an operator or a reader would connect to this line. It reached the live stack
    # as a 500 on registering a trigger, because the session double in the unit tests has no
    # ``keys()`` and answered the iteration the code expected.
    return {agent_id: name for agent_id, name in result}


async def describe_cycle(
    session: AsyncSession, *, source_agent_id: uuid.UUID, agent_id: uuid.UUID
) -> str | None:
    """The cycle a link from ``source_agent_id`` to ``agent_id`` would close, if any.

    Answers a sentence naming the agents in the loop, or ``None``. Called *before* the
    trigger is stored, so the proposed edge is added to the graph by hand rather than read
    back out of it.

    The search is for a path from the target back to the source: adding ``source → target``
    creates a cycle exactly when the target can already reach the source. A link an agent
    makes to itself is the shortest case and is caught by the same test.
    """
    if source_agent_id == agent_id:
        names = await _names(session, {agent_id})
        who = names.get(agent_id, str(agent_id))
        return f"{who} would trigger itself; each run starts another, up to MAX_CHAIN_DEPTH"

    outgoing: dict[uuid.UUID, list[uuid.UUID]] = {}
    for source, target in await _edges(session):
        outgoing.setdefault(source, []).append(target)

    # Breadth-first from the proposed target, so the path reported is the shortest one — the
    # loop an operator is most likely to recognise.
    previous: dict[uuid.UUID, uuid.UUID] = {}
    queue = deque([agent_id])
    seen = {agent_id}
    while queue:
        current = queue.popleft()
        if current == source_agent_id:
            break
        for following in outgoing.get(current, []):
            if following in seen:
                continue
            seen.add(following)
            previous[following] = current
            queue.append(following)
    else:
        return None

    # Walked backwards from the source, which is where the search ended, and then reversed:
    # what comes out is the route that *already exists* from the proposed target back to the
    # source, ending at the source.
    existing = [source_agent_id]
    while existing[-1] != agent_id:
        existing.append(previous[existing[-1]])
    existing.reverse()
    # The proposed edge is what closes it, so the loop to show is that edge followed by the
    # existing route — which already ends where it started. Appending the source again here
    # would draw it twice.
    path = [source_agent_id, *existing]

    names = await _names(session, set(path))
    drawn = " → ".join(names.get(node, str(node)) for node in path)
    return (
        f"this trigger closes a loop: {drawn}. That is allowed — an agent that reprocesses "
        "until a check passes is a legitimate loop — but nothing stops it except "
        "MAX_CHAIN_DEPTH, so make sure it can end."
    )


# --------------------------------------------------------------------------------------
# Firing the links. Everything above this line only inspects the graph.
# --------------------------------------------------------------------------------------


def _source_context(run: RunRow) -> dict[str, Any]:
    """What an ``agent_completion`` template may read (§5.2.1).

    ``source`` rather than ``payload``, because there is no payload: the trigger's input is
    the previous run. ``error`` is offered alongside ``output`` because chaining from a
    failure is a supported case — an error-notification agent has nothing else to say.
    """
    return {
        "source": {
            "run_id": str(run.id),
            "agent_id": str(run.agent_id),
            "status": run.status,
            "input": run.input,
            "output": run.output,
            "error": run.error,
        }
    }


def _stopped_note(depth: int, limit: int, triggers: int) -> AgentEvent:
    """The record that a chain stopped here, written on the run that was its last link."""
    return AgentEvent(
        type=StepType.NOTE,
        iteration=0,
        payload={
            "code": CHAIN_DEPTH_EXCEEDED,
            "chain_depth": depth,
            "max_chain_depth": limit,
            "triggers_not_fired": triggers,
            "warnings": [
                (
                    f"this run is {depth} links into a chain and MAX_CHAIN_DEPTH is {limit}, "
                    f"so {triggers} completion trigger(s) did not fire. The run itself was "
                    "not affected."
                )
            ],
        },
    )


async def fire_completion_triggers(
    session: AsyncSession, run_id: uuid.UUID, *, publish: Publisher, max_chain_depth: int
) -> int:
    """Follow every link out of a finished run. Answers how many were followed.

    Called from its own task after the run reached a terminal state — see the module
    docstring on why it is not in the executor's ``finally``.
    """
    runs = RunRepository(session)
    run = await runs.get(run_id)
    if run is None:
        logger.warning("chain.source_run_missing", run_id=str(run_id))
        return 0
    if run.status not in TERMINAL_STATUSES:
        # Nothing to chain from yet. Returning rather than waiting: whatever writes the
        # terminal state publishes this task again.
        logger.info("chain.source_not_finished", run_id=str(run_id), status=run.status)
        return 0

    triggers = await TriggerRepository(session).completion_triggers_for(run.agent_id, run.status)
    if not triggers:
        return 0

    # Checked after the triggers are known, not before. A run at the depth limit with nothing
    # listening is an ordinary run, and writing "the chain stopped" on it would be a warning
    # about a chain that does not exist.
    if run.chain_depth >= max_chain_depth:
        await runs.add_step(run.id, _stopped_note(run.chain_depth, max_chain_depth, len(triggers)))
        await session.commit()
        logger.warning(
            "chain.depth_exceeded",
            run_id=str(run_id),
            chain_depth=run.chain_depth,
            max_chain_depth=max_chain_depth,
        )
        return 0

    context = _source_context(run)
    depth = run.chain_depth + 1
    fired = 0
    for trigger in triggers:
        outcome = await fire(
            session,
            trigger,
            context,
            publish=publish,
            # The source run's id, which is what makes a redelivery of this task produce the
            # same link rather than a second one. See the module docstring.
            idempotency_key=str(run_id),
            parent_run_id=run_id,
            chain_depth=depth,
            # A paused target is recorded as a failed link rather than skipped, so a pipeline
            # that stopped because somebody paused its second agent is visible as a run.
            paused_agent=PausedAgent.RECORD,
        )
        if outcome.run is not None and outcome.created:
            fired += 1
    if fired:
        logger.info("chain.fired", run_id=str(run_id), links=fired, chain_depth=depth)
    return fired
