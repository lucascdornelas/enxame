"""Runs: the list, one run with everything it did, and the live stream of one.

Two of the three handlers have the ordinary shape of this package. ``stream_run`` does not,
and nearly everything below is about it.

*Subscribe first, read the history second.* Redis pub/sub has no replay: a message exists
only for the subscribers connected at the instant it is published. Reading the history
first loses every step written between the read and the subscription — and if the run also
*finishes* in that window, nothing further is ever published, so a reader whose only exit is
an event waits for ever on a connection nothing will close. ``RedisEventBus.subscription``
exists so that the safe order is the only one on offer, and this module is its caller.

*The price of that order is duplicates, and the ordinal is what pays it.* A step written
before the history read and published after the subscription went live arrives twice. What
tells the two apart is the ordinal the database assigned inside the INSERT — not a count
kept by the reader, which diverges from the maximum for ever after a single rejected insert
or deleted row. It reaches here on ``AgentEvent.ordinal`` and leaves as the frame's SSE
``id``, which makes it the client's deduplication key and its resumption token at once: a
browser's ``EventSource`` sends the last one back as ``Last-Event-ID``, and this route
starts from there rather than replaying a history the client already has.

*What the client is owed is completeness, not order.* ``RunExecutor._publish`` swallows a
failed publish on purpose — a Redis hiccup must not fail a run whose work is already
durable — so the bus can skip an ordinal and go on delivering the ones after it. This
stream therefore keeps ``sent_through`` as a mark that everything up to it has been sent,
not as the highest number it has seen: a live event past the mark is delivered at once, but
only a contiguous one moves the mark, so the read on the way out starts at the hole and
fills it. The guarantee that survives is precise and worth stating as it is — *a client that
saw ``done`` was sent every stored step at least once* — and it costs the two things a
client must therefore be built for: a step may arrive twice, and steps may arrive out of
order. The ordinal answers both, which is why every step frame carries one.

*An event is not the only way a run ends.* The executor publishes what the runtime emitted
and then writes the terminal state through the store, with no frame of its own. A stream
whose terminal check runs only after an event therefore hangs for ever on a run that
finished quietly — so the wait is bounded and the check runs on the timeout tick. That
tick is also why the stream can end at all when the bus is down for the whole run: nothing
here waits on a frame it needs.

*The stream must not hold the request's session.* FastAPI closes a dependency with
``yield`` after the response is finished, and this response finishes when the run does — so
a viewer of a ten-minute run would pin a pool connection and an idle transaction for ten
minutes, blocking VACUUM behind it. Worse, re-reading the status through one session leans
on READ COMMITTED taking a fresh snapshot per statement: under REPEATABLE READ the status
would never appear to change and the loop would never end. This handler therefore asks for
no session at all and opens a short one per look.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import structlog
from fastapi import APIRouter, Header, Query, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from enxame.adapters.local_storage import LocalStorage
from enxame.api.deps import (
    BusDep,
    RequireBuilderDep,
    RequireOperatorDep,
    RequireViewerDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.pagination import decode_cursor, encode_cursor
from enxame.api.schemas import (
    DocumentOut,
    RunFeedbackCreate,
    RunFeedbackOut,
    RunList,
    RunOut,
    RunPromoteToKnowledgeCreate,
    RunStatusOut,
    RunStepOut,
)
from enxame.config import get_settings
from enxame.db.base import get_session_factory
from enxame.db.models import DocumentRow, RunFeedbackRow, RunRow, RunStepRow
from enxame.db.repositories import (
    RUN_LIST_LIMIT,
    DocumentRepository,
    KnowledgeBaseRepository,
    RunFeedbackRepository,
    RunRepository,
)
from enxame.domain.events import AgentEvent
from enxame.domain.models import DocumentStatus, RunStatus
from enxame.domain.protocols import EventBus

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/runs", tags=["runs"])

# The most a single request may read. §4.1 names it, and it is a limit rather than a courtesy:
# this endpoint is unauthenticated on a self-hosted deployment, so an uncapped `limit` is a
# request that reads a table which only ever grows.
MAX_RUN_PAGE = 200

RUN_NOT_FOUND = "run not found"

# The two states a run passes through on its way somewhere; everything else is an end.
# Named as the live pair and subtracted from, rather than listed as the four terminal
# names, because the two mistakes are not the same size: a terminal status missing from a
# list leaves every viewer of such a run waiting for ever on an event that will never come,
# while a live status wrongly counted as terminal ends a stream early — and the client sees
# the rest on reload. This is the same reason ``routes.agents`` writes ``!= "active"``.
LIVE_STATUSES = frozenset({str(RunStatus.PENDING), str(RunStatus.RUNNING)})

# How long a live read waits before going to look at the run's stored state. It sets two
# things at once: the worst-case delay between a run ending quietly and its viewer being
# told, and the rate at which each open viewer queries the database while nothing happens.
# Two seconds is one query per viewer per two seconds against a ``done`` frame nobody
# perceives as late.
POLL_SECONDS = 2.0

# The heartbeat sse_starlette emits between frames (spec §6.2). A stream that is merely
# waiting looks identical to a dead one to any proxy with an idle timeout, and this is what
# tells them apart.
PING_SECONDS = 15


@asynccontextmanager
async def short_session() -> AsyncIterator[AsyncSession]:
    """A session for one look at the database, closed before the next wait begins.

    Deliberately not ``deps.get_session``: that one belongs to FastAPI, which closes it
    after the response — which, for this response, is when the run ends. Written as one
    module-level function for the same reason ``routes.agents.enqueue_run`` is one: it is
    the single seam a test replaces, and replacing it is what lets the stream be driven
    without a database.
    """
    async with get_session_factory()() as session:
        yield session


async def read_state(run_id: uuid.UUID) -> RunStatusOut | None:
    """What the run's row says right now, or ``None`` when there is no such run."""
    async with short_session() as session:
        run = await RunRepository(session).get(run_id)
        return None if run is None else RunStatusOut(status=run.status, iterations=run.iterations)


async def read_steps_after(run_id: uuid.UUID, ordinal: int) -> list[RunStepOut]:
    """The run's stored steps past ``ordinal``, already in the shape a client receives.

    Converted inside the block on purpose. A ``RunStepRow`` handed out of here would be a
    detached instance, and the first attribute that had not happened to be loaded would
    raise from wherever it was finally read — several frames from the session that could
    have answered it.
    """
    async with short_session() as session:
        rows = await RunRepository(session).list_steps(run_id, ordinal)
        return [_step_out(row) for row in rows]


def _step_out(row: RunStepRow) -> RunStepOut:
    return RunStepOut(
        id=str(row.id),
        parent_step_id=str(row.parent_step_id) if row.parent_step_id else None,
        ordinal=row.ordinal,
        iteration=row.iteration,
        type=row.type,
        payload=row.payload,
        duration_ms=row.duration_ms,
    )


def _live_step(event: AgentEvent) -> RunStepOut:
    """A published event as the same frame the stored step produces.

    ``event.ordinal`` is not optional here even though the field is: the caller has already
    refused an event without one, because a frame with no ``id`` is a frame the client
    cannot deduplicate. ``event.id`` is stamped by the same line of the executor, so the
    fallback below is unreachable by the same argument — and it is a fallback rather than an
    assertion because the alternative to an empty key is dropping a step from a live view.
    """
    return RunStepOut(
        id=str(event.id) if event.id else "",
        parent_step_id=str(event.parent_step_id) if event.parent_step_id else None,
        ordinal=event.ordinal or 0,
        iteration=event.iteration,
        type=str(event.type),
        payload=event.payload,
        duration_ms=event.duration_ms,
    )


def _out(row: RunRow, steps: list[RunStepOut] | None = None) -> RunOut:
    return RunOut(
        id=str(row.id),
        agent_id=str(row.agent_id),
        trigger_id=str(row.trigger_id) if row.trigger_id else None,
        parent_run_id=str(row.parent_run_id) if row.parent_run_id else None,
        # ``or 0`` for the reason ``to_agent`` gives about ``provider_params``: the column's
        # default is applied by the INSERT, so a row that has not been flushed carries
        # ``None`` here — and Pydantic answers a 500 for it rather than the zero the default
        # would have produced.
        chain_depth=row.chain_depth or 0,
        status=row.status,
        input=row.input,
        output=row.output,
        error=row.error,
        iterations=row.iterations,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cache_read_tokens=row.cache_read_tokens or 0,
        # ``str`` rather than a cast to float, for the reason ``RunOut.cost_cents`` gives:
        # asyncpg hands back a ``Decimal`` for a ``NUMERIC`` column and this publishes it
        # without passing through a type that cannot hold it exactly.
        cost_cents=str(row.cost_cents if row.cost_cents is not None else 0),
        promoted_to_knowledge_at=row.promoted_to_knowledge_at,
        created_at=row.created_at,
        steps=steps or [],
    )


def _step_frame(step: RunStepOut) -> dict[str, str]:
    """One ``step`` frame, carrying the ordinal twice — in the body, and as the SSE id.

    The id is the half a client does not have to parse: ``EventSource`` exposes it as
    ``event.lastEventId`` and sends it back as ``Last-Event-ID`` after a dropped
    connection, so the same number that lets this stream skip a duplicate lets the next one
    skip the whole history.
    """
    return {"event": "step", "id": str(step.ordinal), "data": step.model_dump_json()}


def _state_frame(name: str, state: RunStatusOut) -> dict[str, str]:
    """A ``status`` or ``done`` frame, serialised rather than interpolated.

    No SSE id: these frames are not steps, and an id would move a reconnecting client's
    resumption point onto something with no place in the history.
    """
    return {"event": name, "data": state.model_dump_json()}


def _resume_from(last_event_id: str | None) -> int:
    """The ordinal a reconnecting client already has, or zero for the whole history.

    Anything at all may arrive in that header — it is echoed from whatever the client
    stored, and a client is not a browser. Nothing but an ordinal can be acted on, and the
    safe reading of everything else is that the client has nothing: replaying a history it
    already has is a duplicate it can drop on the ordinal, while trusting a number that is
    too high would silently withhold steps.
    """
    try:
        return max(int(last_event_id or 0), 0)
    except ValueError:
        return 0


async def run_event_stream(
    run_id: uuid.UUID, bus: EventBus, *, after: int = 0
) -> AsyncIterator[dict[str, str]]:
    """The stored history from ``after`` on, then the live stream, then ``done``.

    Written as a module-level generator rather than a closure inside the handler because it
    is the part with the behaviour: the ordering, the deduplication and the exit are all
    here, and a test drives this directly with a bus and readers that are doubles.
    """
    # Everything at or below this has been sent — not the highest ordinal seen. The two
    # part company the moment the bus skips one, and the whole of the flush below depends
    # on this reading of it.
    sent_through = after
    # Entered before the first read, and the ``async with`` is the whole point — see the
    # module docstring. What it does *not* buy is a clean unwind on a client disconnect:
    # sse_starlette cancels this generator through an anyio cancel scope, and a cancel
    # scope re-delivers, so the first ``await`` in the exit path raises before it can
    # finish. The subscription's connection is reclaimed a moment later all the same, when
    # FastAPI closes ``deps.get_bus`` and the whole client with it — which is why nothing
    # load-bearing may be put in this block's cleanup.
    async with bus.subscription(str(run_id)) as stream:
        for step in await read_steps_after(run_id, sent_through):
            yield _step_frame(step)
            # Safe as the highest ordinal read, unlike the live branch below: this answer
            # came from the record and covers the whole range past the mark, so there is
            # nothing behind the last row it returned that it could have skipped.
            sent_through = step.ordinal

        state = await read_state(run_id)
        announced: str | None = None
        while state is not None and state.status in LIVE_STATUSES:
            if state.status != announced:
                announced = state.status
                yield _state_frame("status", state)

            event = await stream.next_event(timeout=POLL_SECONDS)
            if event is None:
                # The tick, and the only exit this stream has. Nothing arrived — which is
                # what a run that has already finished looks like, because the terminal
                # state is written through the store and never published — so the run's own
                # row is what gets asked.
                state = await read_state(run_id)
                continue
            if event.ordinal is None:
                # A worker that predates the ordinal travelling with the event. Dropped
                # rather than delivered without an id: the step is already durable, and the
                # flush below hands it over at the end with the ordinal it was stored at.
                logger.warning("run.event_without_ordinal", run_id=str(run_id))
                continue
            if event.ordinal <= sent_through:
                # Already sent: the duplicate the subscribe-first ordering buys, or a step
                # this client resumed past.
                continue
            yield _step_frame(_live_step(event))
            if event.ordinal == sent_through + 1:
                # The mark moves only across a contiguous ordinal. A failed publish the
                # executor swallowed leaves a gap, and moving the mark to the far side of
                # it would tell the flush below that the missing steps had been sent — so
                # they would never be, and that client's timeline would keep the hole for
                # as long as the page stayed open. Standing still instead re-reads a few
                # steps the client already has, and it drops them on the ordinal. The
                # events past the gap still go out immediately: withholding them until the
                # flush would stall a live view on a step that is never coming.
                sent_through = event.ordinal

        if state is None:
            # The run was deleted underneath its own stream. There is no terminal state to
            # report and nothing further will be published, so the only honest thing left
            # is to close the stream.
            logger.warning("run.stream_lost_its_run", run_id=str(run_id))
            return

        # Everything past the mark, from the record that does not drop frames: a step
        # written between the history read and the status read, one published while the bus
        # was down, one whose ordinal never arrived, one the bus skipped in the middle. It
        # is the mark being contiguous rather than highest-seen that makes this cover a gap
        # instead of only a truncation, and the two together are what make "a client that
        # saw ``done`` was sent every stored step" hold whatever Redis did. What it does not
        # promise is once, or in order — see the module docstring.
        for step in await read_steps_after(run_id, sent_through):
            yield _step_frame(step)
        yield _state_frame("done", state)


@router.get("", response_model=RunList)
async def list_runs(
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
    agent_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = Query(default=RUN_LIST_LIMIT, ge=1, le=MAX_RUN_PAGE),
) -> RunList:
    """A page of runs, newest first and without steps.

    Until Phase 3 this was a cap and not a page: fifty rows, no cursor, no total. From the
    fifty-first run on, an operator could not reach the older ones **and was not told they
    existed** — and a cron firing once a minute reaches fifty in under an hour, which is
    exactly what the Phase 2 verification did to its own history.

    ``limit`` is bounded at both ends (§4.1). The ceiling is not politeness: this endpoint
    is unauthenticated on a self-hosted deployment, and an unbounded one is a request that
    reads the whole table.

    Steps are left out deliberately: this is the index, and a run's history is per-run and
    unbounded. ``GET /runs/{run_id}`` is where it is read.
    """
    after = None
    if cursor is not None:
        after = decode_cursor(cursor)
        if after is None:
            # 400 rather than starting from the top. A client walking ``next_cursor`` that
            # was quietly handed the first page again would loop for ever over the same rows
            # — a failure that looks like working software, and the harder one to notice.
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                ErrorCode.CURSOR_INVALID,
                "cursor is not one this API issued",
            )

    page = await RunRepository(session).list(
        agent_id=agent_id, after=after, limit=limit, workspace_id=workspace.id
    )
    return RunList(
        items=[_out(row) for row in page.rows],
        # From the last row of *this* page, so the next request resumes at the row after it.
        # Absent when there is nothing further, which is what lets a caller stop.
        next_cursor=(
            encode_cursor(page.rows[-1].created_at, page.rows[-1].id)
            if page.has_more and page.rows
            else None
        ),
    )


@router.get("/{run_id}", response_model=RunOut)
async def get_run(
    run_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
) -> RunOut:
    """One run and every step it recorded.

    Uncapped, and that is a decision rather than an oversight. This is the timeline an
    operator opens to find out what an agent did, so a truncation would have to be a page —
    a cap on its own hides the end of the story and says nothing about having done so,
    which is precisely the complaint against ``list_runs`` above. What bounds the response
    is upstream: at most ``max_iterations`` (≤ 50) iterations, a handful of steps each, and
    each step's payload bounded by what the tool executor is willing to read back. If that
    stops being true it is the payload that needs a limit, not the count.
    """
    repo = RunRepository(session)
    row = await repo.get(run_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)
    return _out(row, [_step_out(step) for step in await repo.list_steps(run_id)])


def revoke_task(task_id: str) -> None:
    """Ask the broker to drop the message, and the worker holding it to stop.

    Named at module level for the reason ``routes.agents.enqueue_run`` is: one seam a test
    can replace, and an import inside the function so that the web process does not build the
    worker's Celery application to answer an unrelated request.

    ``terminate=True`` kills the child process running the task. That is blunt and it is the
    only lever there is — a soft cancellation would need the run loop to poll for it, which
    would put a database read between every model call of every run to serve a button that is
    pressed rarely.
    """
    from enxame.tasks.celery_app import celery_app

    celery_app.control.revoke(task_id, terminate=True)


@router.post("/{run_id}/cancel", response_model=RunOut)
async def cancel_run(
    run_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> RunOut:
    """Stop a run that has not finished (§6.1).

    **The row moves first, then the worker is told.** The transition is conditional on the
    run not having finished, so it is safe against a run that is ending as this arrives — and
    doing it first is what takes a *pending* run out of reach of every worker, since ``claim``
    accepts only ``pending``. That half is exact: a pending run that is cancelled never runs.

    **The running half is best effort, and saying so is the point.** ``revoke(terminate=True)``
    kills the worker's child process, so the run stops — but a run that happened to finish
    between the update above and the signal will have written its own terminal state over the
    cancellation, which is the honest outcome: it did succeed. And a worker that never
    receives the signal — a broker that is down — leaves a row marked ``cancelled`` beside a
    process still working, until the run ends and records what it did.

    **The task is named after the run**, by ``routes.agents.enqueue_run``, so there is no
    handle to look up and no window where a run exists without one.
    """
    repo = RunRepository(session)
    row = await repo.get(run_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)

    if not await repo.cancel(run_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.RUN_ALREADY_FINISHED,
            f"this run has already finished ({row.status}) and cannot be cancelled",
        )
    await session.commit()

    try:
        # In a worker thread, like the enqueue: the control command is a blocking publish,
        # and an unreachable broker would otherwise stop this process's event loop.
        await run_in_threadpool(revoke_task, str(run_id))
    except Exception:
        # The row already says cancelled and no worker can claim it now. A broker that
        # cannot be reached leaves a process that may still be working, which the run's own
        # terminal write or the tick's sweep will settle — neither of which is worth failing
        # this request over.
        logger.warning("run.revoke_failed", run_id=str(run_id), exc_info=True)

    await session.refresh(row)
    return _out(row)


@router.get("/{run_id}/events")
async def stream_run(
    run_id: uuid.UUID,
    bus: BusDep,
    _auth: RequireViewerDep,
    last_event_id: Annotated[str | None, Header()] = None,
) -> EventSourceResponse:
    """Follow one run: its history, then its live steps, then how it ended.

    The run is looked up before the response starts, because it is the last moment a
    missing run can still be a 404 — once the stream is open the status line has been sent
    and the only way left to say it is a frame nobody has agreed on.
    """
    if await read_state(run_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)
    return EventSourceResponse(
        run_event_stream(run_id, bus, after=_resume_from(last_event_id)), ping=PING_SECONDS
    )


def _feedback_out(row: RunFeedbackRow) -> RunFeedbackOut:
    return RunFeedbackOut(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        run_id=str(row.run_id),
        rating=row.rating,  # type: ignore[arg-type]
        corrected_output=row.corrected_output,
        operator_notes=row.operator_notes,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/{run_id}/feedback", response_model=RunFeedbackOut)
async def submit_feedback(
    run_id: uuid.UUID,
    body: RunFeedbackCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> RunFeedbackOut:
    """Record or update human-in-the-loop feedback and corrections for a run."""
    run = await RunRepository(session).get(run_id, workspace_id=workspace.id)
    if run is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)

    repo = RunFeedbackRepository(session)
    row = await repo.upsert(
        run_id=run_id,
        workspace_id=workspace.id,
        rating=body.rating,
        corrected_output=body.corrected_output,
        operator_notes=body.operator_notes,
    )
    await session.commit()
    await session.refresh(row)
    return _feedback_out(row)


@router.get("/{run_id}/feedback", response_model=RunFeedbackOut)
async def get_feedback(
    run_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
) -> RunFeedbackOut:
    """Read the evaluation recorded for a run."""
    run = await RunRepository(session).get(run_id, workspace_id=workspace.id)
    if run is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)

    row = await RunFeedbackRepository(session).get_by_run_id(
        run_id=run_id, workspace_id=workspace.id
    )
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, ErrorCode.FEEDBACK_NOT_FOUND, "feedback not found"
        )

    return _feedback_out(row)


def enqueue_ingestion(document_id: str) -> None:
    """Queue one document for extraction and indexing.

    Isolated at module level as the single seam a test overrides.
    """
    from enxame.tasks.ingestion import ingest_document_task

    ingest_document_task.delay(document_id)


def _document_out(row: DocumentRow) -> DocumentOut:
    return DocumentOut(
        id=str(row.id),
        filename=row.filename,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        status=row.status,
        error=row.error,
        chunk_count=row.chunk_count or 0,
        source_run_id=str(row.source_run_id) if row.source_run_id else None,
        created_at=row.created_at,
    )


@router.post(
    "/{run_id}/promote-to-knowledge",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def promote_to_knowledge(
    run_id: uuid.UUID,
    body: RunPromoteToKnowledgeCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> DocumentOut:
    """Curate and promote an agent run into a knowledge base document."""
    settings = get_settings()

    run = await RunRepository(session).get(run_id, workspace_id=workspace.id)
    if run is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.RUN_NOT_FOUND, RUN_NOT_FOUND)

    kb = await KnowledgeBaseRepository(session).get(
        body.knowledge_base_id, workspace_id=workspace.id
    )
    if kb is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, ErrorCode.BASE_NOT_FOUND, "knowledge base not found"
        )

    documents = DocumentRepository(session)
    if await documents.count(body.knowledge_base_id) >= settings.documents_per_base:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.DOCUMENTS_PER_BASE_EXCEEDED,
            f"this knowledge base already holds {settings.documents_per_base} documents",
        )

    title = body.title.strip() if body.title and body.title.strip() else f"Case {str(run_id)[:8]}"
    filename = f"{title}.md"
    content_bytes = body.content.encode("utf-8")

    storage = LocalStorage(settings.knowledge_storage_root)
    stored_path = await storage.write(content_bytes, suffix=".md")

    row = await documents.create(
        workspace_id=workspace.id,
        knowledge_base_id=body.knowledge_base_id,
        filename=filename,
        content_type="text/markdown",
        size_bytes=len(content_bytes),
        storage_path=stored_path,
        status=str(DocumentStatus.PENDING),
        source_run_id=run_id,
    )

    await RunRepository(session).mark_promoted_to_knowledge(run_id)
    await session.commit()
    document_id = str(row.id)

    try:
        enqueue_ingestion(document_id)
    except Exception as exc:
        logger.exception("knowledge.ingestion_not_queued", document_id=document_id)
        await DocumentRepository(session).mark_failed(row.id, "ingestion not queued")
        await session.commit()
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            ErrorCode.INGESTION_NOT_QUEUED,
            "ingestion not queued",
        ) from exc

    return _document_out(row)
