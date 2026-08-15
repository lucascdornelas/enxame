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
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import structlog
from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from enxame.adapters.chat_models import (
    ProviderNotConfiguredError,
    UnsupportedProviderError,
    probe_model,
)
from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    AGENT_WRITE_FIELDS,
    AgentCreate,
    AgentList,
    AgentOut,
    AgentPatch,
    AgentWrite,
    RunCreate,
    RunOut,
    SubagentOut,
    SubagentWrite,
)
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import (
    AgentRepository,
    KnowledgeBaseRepository,
    RunRepository,
    SubagentLink,
    ToolRepository,
)
from enxame.domain.governance import month_window
from enxame.domain.models import (
    AGENT_ACTIVE,
    AGENT_ARCHIVED,
    AGENT_PAUSED,
    MAX_DELEGATION_DEPTH,
    MONTHLY_COST_CAP,
    MixedEmbeddingModelsError,
    one_embedding,
    refusal_for,
)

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

    # The task is named after the run, and that is what makes a cancellation possible: a
    # revoke needs a task id, and the alternative — reading one back off ``delay`` and
    # writing it to a column — leaves a window where the run exists and its handle does not,
    # which is exactly the window somebody presses cancel in. Run ids are UUIDs, so no two
    # tasks ever share one, and a retry keeps the id it was published under.
    execute_run.apply_async(args=[run_id], task_id=run_id)


def _out(row: AgentRow, spent: Decimal | None = None) -> AgentOut:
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
        paused_reason=row.paused_reason,
        # Strings, not numbers: the columns are ``NUMERIC`` and JSON has one numeric type.
        monthly_cap_cents=None if row.monthly_cap_cents is None else str(row.monthly_cap_cents),
        month_to_date_cents=None if spent is None else str(spent),
        tool_ids=[str(tool.id) for tool in row.tools],
        knowledge_base_ids=[str(base.id) for base in row.knowledge_bases],
        subagents=[
            SubagentOut(
                subagent_id=str(link.subagent_id), alias=link.alias, task_hint=link.task_hint
            )
            for link in row.subagents
        ],
        # ``or`` on the two with client-side defaults, for the reason ``to_agent`` gives about
        # ``provider_params``: a row the INSERT has not touched carries ``None`` where the
        # column's default will be, and the response model does not accept one.
        memory_enabled=row.memory_enabled if row.memory_enabled is not None else True,
        memory_summary=row.memory_summary,
        memory_summary_runs=row.memory_summary_runs or 0,
        memory_updated_at=row.memory_updated_at,
        created_at=row.created_at,
    )


def _readable(error: Any) -> str:
    """One of Pydantic's errors as a sentence naming the field it is about.

    ``loc`` is a tuple of path elements and ``msg`` is the reason; the default rendering of
    the whole list is a repr of dictionaries, which is not something to put in front of an
    operator.
    """
    where = ".".join(str(part) for part in error.get("loc", ()))
    why = error.get("msg", "is invalid")
    return f"{where}: {why}" if where else str(why)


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


async def _check_links(
    session: SessionDep, tool_ids: list[uuid.UUID], base_ids: list[uuid.UUID]
) -> None:
    """Refuse ids that name nothing, and bases that cannot be searched together.

    Checked before anything is written, because the alternative is unreadable. Every link
    row carries a foreign key, so an unknown id is refused at flush as an ``IntegrityError``
    — the same exception a duplicate agent name produces, and nothing this layer can read off
    it says which constraint spoke. The handler would then answer 409 "an agent with that
    name already exists" to a request whose name was fine.

    Shared by ``POST`` and ``PATCH`` since Phase 4: an edit can name a tool that was deleted
    since the agent was created, which is the same mistake arriving later.
    """
    known = await ToolRepository(session).existing_ids(tool_ids)
    unknown = sorted(str(tool_id) for tool_id in tool_ids if tool_id not in known)
    if unknown:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.UNKNOWN_TOOL_IDS,
            "no tool is registered under: " + ", ".join(unknown),
        )

    # The same check for the bases, and one more on top of it. Existence is refused for the
    # reason above; the embedding model is refused because §4.5 makes it the difference
    # between a search that ranks and one that only appears to — see ``one_embedding``.
    bases = await KnowledgeBaseRepository(session).refs(base_ids)
    attached = {base.id for base in bases}
    missing = sorted(str(base_id) for base_id in base_ids if str(base_id) not in attached)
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


def _links(subagents: list[SubagentWrite]) -> list[SubagentLink]:
    """The request's delegations as the repository writes them.

    A translation of three fields, and it exists so the handler does not hand an API schema to
    the data layer: ``SubagentLink`` is what a writer needs — an id, a name, a sentence — and
    nothing below this line should have to know what a request body looks like.
    """
    return [
        SubagentLink(subagent_id=e.subagent_id, alias=e.alias, task_hint=e.task_hint)
        for e in subagents
    ]


async def _check_subagents(
    session: SessionDep, coordinator_id: uuid.UUID | None, subagents: list[SubagentWrite]
) -> None:
    """Every rule about delegation that needs the stored rows (§4.3).

    Checked before anything is written, like ``_check_links`` and for the same reason: the
    constraints on ``agent_subagents`` fire at flush as an ``IntegrityError`` that this layer
    cannot read a cause off, so a request refused here by name is the difference between a
    sentence an operator can act on and "an agent with that name already exists".

    ``coordinator_id`` is ``None`` on a registration, where the agent has no id yet. That
    makes the self-reference check unnecessary rather than skipped: an id that does not exist
    cannot be in the list.

    **Depth is checked in both directions**, because both orders of editing exist. An agent
    already acting as somebody's subagent may not be given subagents of its own, and an agent
    that has subagents may not be handed to a coordinator. Checking one side only leaves the
    other order as the way to build the thing §4.3 forbids.
    """
    if not subagents:
        return

    wanted = [entry.subagent_id for entry in subagents]
    if coordinator_id is not None and coordinator_id in wanted:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.SUBAGENT_IS_SELF,
            "an agent cannot delegate to itself",
        )

    repo = AgentRepository(session)
    rows = await repo.rows_by_ids(wanted)
    found = {row.id: row for row in rows}
    missing = sorted(str(agent_id) for agent_id in wanted if agent_id not in found)
    if missing:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.UNKNOWN_SUBAGENTS,
            "no agent is registered under: " + ", ".join(missing),
        )

    inactive = sorted(row.name for row in rows if row.status != AGENT_ACTIVE)
    if inactive:
        # An archived or paused subagent refuses every run, so a coordinator holding one is a
        # coordinator with a tool that always fails. Refused at registration rather than
        # discovered mid-run, which is the whole argument of this module.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.SUBAGENT_NOT_ACTIVE,
            "these agents are not active and would refuse every delegation: " + ", ".join(inactive),
        )

    coordinators = sorted(row.name for row in rows if row.subagents)
    if coordinators:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.SUBAGENT_DEPTH_EXCEEDED,
            f"delegation goes {MAX_DELEGATION_DEPTH} level deep, and these already delegate "
            "to somebody: " + ", ".join(coordinators),
        )

    if coordinator_id is not None and await repo.is_a_subagent(coordinator_id):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.SUBAGENT_DEPTH_EXCEEDED,
            f"delegation goes {MAX_DELEGATION_DEPTH} level deep, and this agent is already "
            "a subagent of another one",
        )


async def _check_model_reachable(provider: str, model: str) -> None:
    """Ask the vendor whether this deployment's key reaches this pair, before storing it.

    ``AgentWrite`` already refuses a provider this deployment holds no key for, and a model
    the provider does not serve. Neither can answer the question this does: the catalogue in
    ``adapters.chat_models`` is hand-kept and says what the *code* knows how to ask for, while
    what a particular key is entitled to is the vendor's to say. The two disagree in practice
    — the Phase 4 verification found ``gemini-2.5-flash`` in the catalogue, offered by the
    form, and answered by Google with "no longer available to new users".

    Unchecked, that lands as a 404 inside a worker minutes later, on a run somebody was
    waiting for, in the vendor's words. It has cost a live run in three phases running. The
    probe route (§6.1) was Phase 4's answer and is advisory — an operator has to think to
    press it — so this is where the same question stops being optional.

    **It costs a small paid request, so it is asked only when the pair is being written**: a
    patch that renames an agent or edits its guidance makes no call. And it is asked before
    anything is written, which is the difference between a refusal and a stored agent that
    cannot run.

    A vendor that is merely *down* refuses the edit too. That is the deliberate half: this
    cannot tell "your key is not entitled to this" from "the vendor is unreachable right now",
    and of the two possible mistakes, refusing an edit somebody can retry is the cheaper one.
    """
    try:
        await probe_model(provider, model)
    except (ProviderNotConfiguredError, UnsupportedProviderError):
        # This deployment's own refusals, which ``AgentWrite`` has already made in its own
        # words. Re-reporting them here as "unreachable" would send an operator looking at
        # the vendor for a line missing from `.env`.
        raise
    except Exception as exc:
        # Blind on purpose: every SDK under this raises its own hierarchy, and what the vendor
        # said is the whole value of the message — it is what tells an operator whether to fix
        # the name or the key.
        logger.info("agent.model_unreachable", provider=provider, model=model)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.MODEL_UNREACHABLE,
            f"{provider} refuses {model} for this deployment's key: {type(exc).__name__}: {exc}",
        ) from exc


@router.get("", response_model=AgentList)
async def list_agents(session: SessionDep, include_archived: bool = False) -> AgentList:
    """Every agent that can still be used, and optionally the ones that cannot.

    Archived agents are out by default: this list is what the interface offers to run and to
    attach a trigger to, and an archived agent refuses both. ``include_archived`` exists
    because their runs are still in the history and a screen showing one has to be able to
    name the agent it belonged to.
    """
    rows = await AgentRepository(session).list(include_archived=include_archived)
    return AgentList(items=[_out(row) for row in rows])


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(payload: AgentCreate, session: SessionDep) -> AgentOut:
    """Register an agent and attach the tools it names."""
    await _check_links(session, payload.tool_ids, payload.knowledge_base_ids)
    # ``None`` for the coordinator: it has no id yet, which makes the self-reference check
    # unnecessary rather than skipped — an id that does not exist cannot be in the list.
    await _check_subagents(session, None, payload.subagents)
    await _check_model_reachable(payload.provider, payload.model)

    try:
        row = await AgentRepository(session).create(
            tool_ids=payload.tool_ids,
            knowledge_base_ids=payload.knowledge_base_ids,
            subagents=_links(payload.subagents),
            name=payload.name,
            objective=payload.objective,
            guidance=payload.guidance,
            provider=payload.provider,
            model=payload.model,
            provider_params=payload.provider_params,
            max_iterations=payload.max_iterations,
            monthly_cap_cents=payload.monthly_cap_cents,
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
    """One agent, and — only here — what it has spent this month.

    The month's spend is a ``SUM`` over this agent's runs, so it is computed for the detail
    and not for the list: a catalogue of twenty agents would otherwise be twenty aggregate
    queries on a screen that is mostly read. It is computed even when there is no ceiling,
    because "what has this cost" is a question worth answering before somebody sets one.
    """
    repo = AgentRepository(session)
    row = await repo.get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)

    _, start, end = month_window(datetime.now(UTC))
    return _out(row, await repo.month_to_date_cents(agent_id, start, end))


@router.patch("/{agent_id}", response_model=AgentOut)
async def patch_agent(agent_id: uuid.UUID, payload: AgentPatch, session: SessionDep) -> AgentOut:
    """Edit an agent, pause it, archive it, or reset what it has learned.

    **The edit is validated by merging, not by field.** A patch naming only ``provider``
    leaves the stored ``model`` beside it, and the pair is what decides whether a run can
    happen at all — ``google`` over a stored ``claude-opus-5`` is the exact pairing the
    catalogue was built to refuse, and it would surface as a 404 from the vendor, inside a
    worker, minutes later. So the stored values are overlaid with what arrived and the
    *result* goes through ``AgentWrite``, which is the same model a registration passes.

    **Editing does not version.** A run recorded yesterday is read under today's
    configuration, and that is a decision (phase 4 plan, D3) rather than an oversight — see
    ``AgentPatch``.

    ``exclude_unset`` is what makes this partial: a client sending only ``status`` leaves the
    reason as it was, and one sending ``"paused_reason": null`` clears it. Truthiness could
    not tell those two apart.
    """
    repo = AgentRepository(session)
    row = await repo.get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)

    fields = payload.model_dump(exclude_unset=True)
    written = {field: value for field, value in fields.items() if field in AGENT_WRITE_FIELDS}

    if written:
        # The agent as it would be, validated as a whole. ``tool_ids`` and
        # ``knowledge_base_ids`` are read off the relationships rather than off columns —
        # they are link tables — so the merge below is the only place the two representations
        # meet.
        current = {
            "name": row.name,
            "objective": row.objective,
            "guidance": row.guidance,
            "provider": row.provider,
            "model": row.model,
            "provider_params": row.provider_params or {},
            "max_iterations": row.max_iterations,
            "tool_ids": [tool.id for tool in row.tools],
            "knowledge_base_ids": [base.id for base in row.knowledge_bases],
            "subagents": [
                {
                    "subagent_id": link.subagent_id,
                    "alias": link.alias,
                    "task_hint": link.task_hint,
                }
                for link in row.subagents
            ],
            "monthly_cap_cents": row.monthly_cap_cents,
        }
        try:
            merged = AgentWrite.model_validate({**current, **written})
        except ValidationError as exc:
            # One code for every rule in the model. The sentence is Pydantic's and names the
            # field and the reason; a code per rule would be a vocabulary that has to be kept
            # in step with a validator list, for refusals an operator reads once and fixes.
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.AGENT_INVALID,
                "; ".join(_readable(error) for error in exc.errors()),
            ) from exc

        await _check_links(session, merged.tool_ids, merged.knowledge_base_ids)
        # On the merged list for the reason the model pair is checked merged: a patch naming
        # only ``subagents`` is validated against the agent it would produce, and this agent's
        # own id is now known — so the self-reference check applies where a create had nothing
        # to compare against.
        await _check_subagents(session, row.id, merged.subagents)

        # On the merged pair, and only when this patch touched it. The pair is what a run
        # builds a client from, so an edit naming only ``model`` is checked against the
        # provider the agent already had — the same merge the validation above rests on. An
        # edit that names neither makes no call, because a probe is paid for.
        if "provider" in written or "model" in written:
            await _check_model_reachable(merged.provider, merged.model)

        for field in (
            "name",
            "objective",
            "guidance",
            "provider",
            "model",
            "max_iterations",
            "monthly_cap_cents",
        ):
            setattr(row, field, getattr(merged, field))
        row.provider_params = merged.provider_params

    for field, value in fields.items():
        if field not in AGENT_WRITE_FIELDS:
            setattr(row, field, value)

    if "memory_summary" in fields and fields["memory_summary"] is None:
        # The count and the timestamp go with the summary. ``memory_summary_runs`` records how
        # many runs the *stored* summary was built from, so after a reset it is zero — left as
        # it was it would still lock correctly and would report a summary of seven runs where
        # there is none.
        row.memory_summary_runs = 0
        row.memory_updated_at = None

    try:
        # Links after the columns and inside the same transaction: a rewrite that fails on the
        # name must not leave an agent whose tools changed and whose name did not.
        await repo.replace_links(
            row,
            tool_ids=fields.get("tool_ids"),
            knowledge_base_ids=fields.get("knowledge_base_ids"),
            # ``fields`` rather than ``merged``, like the two above: what is in it is what the
            # patch *mentioned*, and a list nobody mentioned must be left alone rather than
            # rewritten with what was already there.
            subagents=None if "subagents" not in fields else _links(merged.subagents),
        )
        await session.commit()
    except IntegrityError as exc:
        # With the ids checked above, the name is the constraint left that a client can
        # violate — the same one ``create_agent`` answers for.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.AGENT_NAME_TAKEN,
            "an agent with that name already exists",
        ) from exc

    logger.info("agent.patched", agent_id=str(agent_id), status=row.status)
    return _out(row)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(agent_id: uuid.UUID, session: SessionDep) -> None:
    """Remove an agent that never ran. Anything with a history is archived instead.

    ``runs.agent_id`` is ``ON DELETE CASCADE``, so deleting an agent with runs would take
    every run, every step and every cost figure attached to it — and the agent an operator
    reaches for the delete button on is usually the one that misbehaved or spent too much,
    whose record is precisely what somebody will want to read afterwards. The database would
    do it silently and there would be nothing left to notice it by.

    So the history is the gate, and the refusal names the alternative: archiving takes the
    agent out of every list, refuses every run, and keeps the record. An agent that never ran
    has no record to keep, and deleting it is the tidier answer to a registration mistake.
    """
    repo = AgentRepository(session)
    row = await repo.get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)

    if await repo.run_count(agent_id) > 0:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.AGENT_HAS_RUNS,
            "this agent has runs, and deleting it would delete them: "
            'archive it instead (PATCH with {"status": "archived"})',
        )

    await repo.delete(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        # ``agent_subagents.subagent_id`` is ``ON DELETE RESTRICT``, so this is a coordinator
        # still delegating to the agent being deleted. Caught rather than pre-checked, unlike
        # the run count above: the constraint is the authority, and a query asking the same
        # question first would be a second opinion with a window between it and the delete.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.SUBAGENT_IN_USE,
            "another agent delegates to this one: remove it from that agent's subagents first",
        ) from exc
    logger.info("agent.deleted", agent_id=str(agent_id))


@router.post("/{agent_id}/resume", response_model=AgentOut)
async def resume_agent(agent_id: uuid.UUID, session: SessionDep) -> AgentOut:
    """Let a paused agent run again — and, for a cost pause, say so about this month.

    §5.5 makes resumption manual on purpose: automatic monthly resumption would hide an agent
    in a loop until the next invoice. What this route adds to a plain ``PATCH`` is the second
    half of that decision, and without it the button is decorative.

    **Why an override is written.** A month's spend does not go down when an agent is
    resumed — those runs happened, and their cost is recorded. So the next run ends,
    ``apply_cost_ceiling`` sums the same month, finds the same excess, and pauses the agent
    again: the operator's decision would last exactly one run. The mark records that somebody
    looked at the number and said continue, and it expires when the month does.

    **Only for a cost pause.** An agent paused by hand has nothing to override, and writing a
    mark for it would silently switch off a ceiling it was never near.

    Idempotent: an agent that is already active is answered with itself. Two clicks, a stale
    page and a retried request are all the same intention, and a 409 would make the second
    one read as a fault.
    """
    repo = AgentRepository(session)
    row = await repo.get_row(agent_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND)

    if row.status == AGENT_ARCHIVED:
        # Archiving is not a stop to be lifted; it is a decision about an agent somebody
        # finished with. Bringing one back is an edit, and it says so.
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.AGENT_ARCHIVED,
            "this agent is archived, not paused: bring it back by editing its status",
        )

    if row.status != AGENT_ACTIVE:
        if row.paused_reason == MONTHLY_COST_CAP:
            month, start, end = month_window(datetime.now(UTC))
            row.cap_override_month = month
            logger.info("agent.cost_cap_overridden", agent_id=str(agent_id), month=month)
        row.status = AGENT_ACTIVE
        row.paused_reason = None
        await session.commit()

    _, start, end = month_window(datetime.now(UTC))
    return _out(row, await repo.month_to_date_cents(agent_id, start, end))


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
    if agent.status != AGENT_ACTIVE:
        # The word follows the status now that there are three: an operator reading
        # ``agent_paused`` on a run an *archived* agent refused would go looking for a pause
        # that nobody applied.
        raise ApiError(
            status.HTTP_409_CONFLICT, ErrorCode.AGENT_NOT_ACTIVE, refusal_for(agent.status)
        )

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
