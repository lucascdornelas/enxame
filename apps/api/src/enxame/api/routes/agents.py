"""Agents: register one, read it back, and start a run by hand.

Thin for the same reason ``routes.tools`` is thin — what a valid agent looks like belongs
to ``AgentCreate``, and what a stored row means belongs to ``db.repositories``. Two
decisions are genuinely this layer's, and both are about a run that has been asked for and
may never happen:

*The refusal gate.* An agent that is not active does not run, and the route says so before
a row is written. ``RunExecutor`` applies the same rule again from the worker's side, and
they are deliberately spelled the same way: whoever pauses an agent between the request and
the delivery has to be caught by the second one.

*The queue is not the database.* The run's row is committed before the task is published,
because a worker can claim a run before the route's transaction closes. That ordering is
what makes an enqueue failure interesting: the row is durable and no worker will ever see
it, so this module owns getting it out of ``pending``.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    AgentCreate,
    AgentList,
    AgentOut,
    AgentPatch,
    RunCreate,
    RunOut,
)
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import (
    AgentRepository,
    KnowledgeBaseRepository,
    RunRepository,
    ToolRepository,
)
from enxame.domain.models import AGENT_PAUSED, MixedEmbeddingModelsError, one_embedding

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/agents", tags=["agents"])

AGENT_NOT_FOUND = "agent not found"

# The one code every side of the refusal publishes: this route in ``detail``, the executor in
# the run's ``error`` column, and the trigger firing service in both — so an operator reading
# a failed run and an operator reading a rejected request are reading the same word. It names
# the refusal rather than the status: a third status would need a vocabulary of its own, and
# that is the Phase 4 conversation.
AGENT_NOT_ACTIVE = AGENT_PAUSED

# Stored on the run and returned to the caller, deliberately the same sentence: the row is
# where an operator will look afterwards, and it should not describe the failure differently
# from the response that reported it.
RUN_NOT_QUEUED = "the run could not be queued: the task broker did not accept it"


def enqueue_run(run_id: str) -> None:
    """Publish the run to the worker's queue.

    The import is inside the function, and that is the entire reason this function exists.
    ``enxame.tasks.runs`` is the worker's composition root: importing it loads LangGraph,
    the Redis bus and the HTTP tool executor into whichever process asked — so a module-level
    import here would build the whole runtime inside the web process, which never executes a
    graph, and would make a broken install of any of them take out ``/health`` as well, the
    one endpoint that exists to say what is broken.

    What it is *not*, despite the note in the plan: a way of keeping this module importable
    without an environment. ``@celery_app.task`` on an unfinalized application returns a
    ``PromiseProxy``, so the import costs nothing and resolves no settings; what finalizes
    the application — and therefore reads ``ANTHROPIC_API_KEY``, ``DATABASE_URL`` and
    ``REDIS_URL`` — is the first attribute touched on the task, which is ``delay`` below.
    That is a request-time cost in a process that has those variables.

    Naming it at module level rather than inlining the import also gives every test one seam
    to replace, without importing Celery at all.
    """
    from enxame.tasks.runs import execute_run

    execute_run.delay(run_id)


def _out(row: AgentRow) -> AgentOut:
    """The agent as the operator's page shows it — including tools that are switched off.

    Deliberately not the same list ``to_agent`` builds, which drops disabled tools before
    they can be bound to a chat model. The two answer different questions: the runtime
    needs what this agent can call *now*, and the page needs what it was configured with,
    because a tool that vanished from the agent it is attached to is indistinguishable from
    one that was never attached — and re-enabling is then the one repair nobody can find.
    ``ToolOut.enabled`` is where a client learns which of these are currently inert.
    """
    return AgentOut(
        id=str(row.id),
        name=row.name,
        objective=row.objective,
        guidance=row.guidance,
        provider=row.provider,
        model=row.model,
        max_iterations=row.max_iterations,
        status=row.status,
        tool_ids=[str(tool.id) for tool in row.tools],
        knowledge_base_ids=[str(base.id) for base in row.knowledge_bases],
        # ``or`` on the two with client-side defaults, for the reason ``to_agent`` gives about
        # ``provider_params``: a row the INSERT has not touched carries ``None`` where the
        # column's default will be, and the response model does not accept one.
        memory_enabled=row.memory_enabled if row.memory_enabled is not None else True,
        memory_summary=row.memory_summary,
        memory_summary_runs=row.memory_summary_runs or 0,
        memory_updated_at=row.memory_updated_at,
        created_at=row.created_at,
    )


def _pending_run_out(run: RunRow) -> RunOut:
    """A run that exists and has not started. The counters are zero by definition.

    Written as literals rather than read off the row: the columns carry client-side
    defaults that SQLAlchemy applies during the flush, so reading them back would make the
    response depend on which defaults had been populated at that moment rather than on what
    is true of a run nobody has executed yet.
    """
    return RunOut(
        id=str(run.id),
        agent_id=str(run.agent_id),
        status=run.status,
        input=run.input,
        output=None,
        error=None,
        iterations=0,
        input_tokens=0,
        output_tokens=0,
        created_at=run.created_at,
    )


@router.get("", response_model=AgentList)
async def list_agents(session: SessionDep) -> AgentList:
    rows = await AgentRepository(session).list()
    return AgentList(items=[_out(row) for row in rows])


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(payload: AgentCreate, session: SessionDep) -> AgentOut:
    """Register an agent and attach the tools it names."""
    # Checked before anything is written, because the alternative is unreadable. Every link
    # row carries a foreign key to ``tools.id``, so an unknown id is refused at flush as an
    # ``IntegrityError`` — the same exception a duplicate agent name produces, and nothing
    # this layer can read off it says which constraint spoke. The handler below would then
    # answer 409 "an agent with that name already exists" to a request whose name was fine.
    known = await ToolRepository(session).existing_ids(payload.tool_ids)
    unknown = sorted(str(tool_id) for tool_id in payload.tool_ids if tool_id not in known)
    if unknown:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.UNKNOWN_TOOL_IDS,
            "no tool is registered under: " + ", ".join(unknown),
        )

    # The same check for the bases, and one more on top of it. Existence is refused for the
    # reason above; the embedding model is refused because §4.5 makes it the difference
    # between a search that ranks and one that only appears to — see ``one_embedding``.
    bases = await KnowledgeBaseRepository(session).refs(payload.knowledge_base_ids)
    attached = {base.id for base in bases}
    missing = sorted(
        str(base_id) for base_id in payload.knowledge_base_ids if str(base_id) not in attached
    )
    if missing:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.UNKNOWN_KNOWLEDGE_BASES,
            "no knowledge base is registered under: " + ", ".join(missing),
        )
    try:
        one_embedding(bases)
    except MixedEmbeddingModelsError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.MIXED_EMBEDDING_MODELS, str(exc)
        ) from exc

    try:
        row = await AgentRepository(session).create(
            tool_ids=payload.tool_ids,
            knowledge_base_ids=payload.knowledge_base_ids,
            name=payload.name,
            objective=payload.objective,
            guidance=payload.guidance,
            provider=payload.provider,
            model=payload.model,
            provider_params=payload.provider_params,
            max_iterations=payload.max_iterations,
        )
        await session.commit()
    except IntegrityError as exc:
        # With the ids checked above, the name is the constraint left that a client can
        # violate. What survives is a narrow race — a tool deleted between the check and
        # the flush — which lands here and is reported as a name collision. Closing it
        # would mean locking every named tool for the length of the insert, which is a real
        # cost against a window that requires someone to delete a tool in the same instant
        # as an agent is created to claim it.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.AGENT_NAME_TAKEN,
            "an agent with that name already exists",
        ) from exc

    return _out(row)


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: uuid.UUID, session: SessionDep) -> AgentOut:
    row = await AgentRepository(session).get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)
    return _out(row)


@router.patch("/{agent_id}", response_model=AgentOut)
async def patch_agent(agent_id: uuid.UUID, payload: AgentPatch, session: SessionDep) -> AgentOut:
    """Pause an agent, or let it run again.

    Deliberately the only two columns reachable. Phase 1 shipped no ``PATCH`` at all, which
    left the pause gate — tested, implemented on both sides, and named in the spec — with no
    way to reach it except a ``psql`` session; ``paused_reason`` was a column nothing could
    fill. Editing an agent's objective, guidance or tools is a larger question that brings
    versioning with it (a run recorded yesterday would otherwise be read under today's
    configuration), and it is not answered here.

    ``exclude_unset`` is what makes this a partial update rather than a replacement: a client
    sending only ``status`` leaves the reason as it was, and one sending ``"paused_reason":
    null`` clears it. Truthiness could not tell those two apart.
    """
    row = await AgentRepository(session).get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)

    fields = payload.model_dump(exclude_unset=True)
    for field, value in fields.items():
        setattr(row, field, value)

    if "memory_summary" in fields and fields["memory_summary"] is None:
        # The count and the timestamp go with the summary. ``memory_summary_runs`` records how
        # many runs the *stored* summary was built from, so after a reset it is zero — left as
        # it was it would still lock correctly and would report a summary of seven runs where
        # there is none.
        row.memory_summary_runs = 0
        row.memory_updated_at = None

    await session.commit()
    logger.info("agent.patched", agent_id=str(agent_id), status=row.status)
    return _out(row)


@router.post("/{agent_id}/run", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def run_agent(agent_id: uuid.UUID, payload: RunCreate, session: SessionDep) -> RunOut:
    """Record a run and hand it to a worker. 202: nothing has executed when this returns."""
    agent = await AgentRepository(session).get_row(agent_id)
    if agent is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)
    # ``!= "active"`` rather than ``== "paused"``, matching ``RunExecutor`` exactly. This is
    # a refusal gate: read as an equality it starts running the agents it was written to
    # stop on the day a third status arrives — archived, over budget — and the two gates
    # would begin disagreeing about the same agent, one refusing and one not.
    if agent.status != "active":
        raise ApiError(status.HTTP_409_CONFLICT, ErrorCode.AGENT_NOT_ACTIVE, AGENT_NOT_ACTIVE)

    run = await RunRepository(session).create(agent_id, payload.input)
    # Committed before the task is published, not after. A worker can claim the run between
    # the publish and the end of this transaction, and it would find a run that does not yet
    # exist to load.
    await session.commit()

    try:
        # In a worker thread because ``delay`` is a blocking publish: with Celery's default
        # ``task_publish_retry`` it also sleeps between attempts, so an unreachable broker
        # stops this process's event loop — every other request in flight — for as long as
        # the retries take.
        await run_in_threadpool(enqueue_run, str(run.id))
    except Exception as exc:
        # Blind on purpose. A broker client fails in as many ways as there are layers under
        # it — kombu's ``OperationalError``, a socket error, a DNS failure from redis-py —
        # and every one of them leaves the same thing behind: a committed ``pending`` run
        # that no worker was ever told about. Phase 1 has no sweep over stale rows, so
        # nothing else will ever end it, and ``pending`` is also what a run merely waiting
        # for a busy worker looks like — so it is not even visible as a fault.
        #
        # ``abandon`` is conditional on the run still being pending because a publish can
        # reach the broker and the call still raise afterwards; the same UPDATE that stops
        # two deliveries executing one run stops this route overwriting a worker that is
        # already executing it.
        if await RunRepository(session).abandon(run.id, RUN_NOT_QUEUED):
            await session.commit()
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE, ErrorCode.RUN_NOT_QUEUED, RUN_NOT_QUEUED
            ) from exc
        # It was no longer pending, so the message did reach the broker and a worker has
        # already started the run — the call raised on something that happened afterwards.
        # Reporting failure here would send the operator to resubmit work that is running,
        # and the provider would be paid for it twice.
        await session.commit()
        logger.warning("run.enqueue_raised_after_publish", run_id=str(run.id), exc_info=True)

    return _pending_run_out(run)
