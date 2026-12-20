"""A demonstrable deployment in one command (F4.6).

``make seed`` fills an empty instance with one of everything the product is made of: a tool
an agent can call, an agent that calls it, a knowledge base with a document in it, a trigger,
and a coordinator that hands part of its work to a second agent. What that buys is the answer
to "what does this thing do" without an operator having to invent a plausible tool and a
plausible objective first — which is the step most people give up at (CA2).

**Idempotent, by name.** Every entity here has a unique name, so a second run finds what the
first one made and leaves it alone. That matters more than it sounds: ``make seed`` is the
command somebody runs when they are not sure whether they ran it, and a version that
duplicated or that failed on a duplicate would make the uncertainty worse.

**The trigger is created disabled, and that is the important line in this file.** Phases 2
and 3 each burned a day's provider quota on a schedule that was left on — a cron firing every
minute, plus chaining, is a bill that grows while nobody is looking. A seed that started
firing on the machine of somebody evaluating the product would repeat that on their quota,
and they would have no idea why. Enabling it is one click, and it is a click somebody makes
on purpose.

**No provider key is required.** The tool is a public HTTP endpoint, the base embeds locally,
and nothing here starts a run — so seeding costs nothing and works on a deployment that has
configured nothing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.embedders import dimensions_of
from enxame.adapters.local_storage import LocalStorage
from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.db.models import (
    AgentRow,
    AgentSubagentRow,
    DocumentRow,
    KnowledgeBaseRow,
    ToolRow,
    TriggerRow,
    WorkspaceRow,
)
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG, DocumentStatus

logger = structlog.get_logger(__name__)

TOOL_NAME = "get_forecast"
AGENT_NAME = "weather-briefing"
BASE_NAME = "runbooks"
TRIGGER_NAME = "weather-briefing-every-morning"
DOCUMENT_NAME = "worker.md"

# The delegation pair (§3.5.4). Two more agents rather than a role given to ``weather-briefing``,
# and the reason is what an operator does next: an agent somebody delegates to cannot be deleted
# while the link exists (``ON DELETE RESTRICT``) and cannot be given subagents of its own
# (depth 1). Both are correct refusals and both would arrive as a surprise on the one agent the
# README tells a newcomer to run first.
SUBAGENT_NAME = "runbook-reader"
COORDINATOR_NAME = "ops-briefing"

#: The tool name the model sees is ``delegate_to_<alias>``, so the alias is constrained to what
#: a tool name may hold rather than to what reads nicely.
SUBAGENT_ALIAS = "runbooks"

# The hint does for a delegation what ``description`` does for a tool: it is the only text the
# model reads when deciding whether to hand the work over. Written here the way the interface
# asks an operator to write one — what to send it, and what not to — because this is the
# example everybody copies. A vague hint is a subagent that is never used, or one that is used
# for everything, and neither failure looks like anything at all.
SUBAGENT_TASK_HINT = (
    "Questions the operational documentation answers: how to restart a service, what to do "
    "about a run or a document that is stuck. Send it the whole question, including anything "
    "you already worked out — it cannot see this conversation. Do not send it questions about "
    "the weather; it has no tools."
)

#: A public endpoint that needs no key, so seeding works on a deployment that configured
#: nothing. Open-Meteo answers plain JSON over HTTPS, which is what the SSRF guard requires.
TOOL_CONFIG = {
    "method": "GET",
    "url_template": (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude={latitude}&longitude={longitude}&current=temperature_2m"
    ),
}

TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "latitude": {"type": "number", "description": "Decimal degrees, north positive."},
        "longitude": {"type": "number", "description": "Decimal degrees, east positive."},
    },
    "required": ["latitude", "longitude"],
}

# Written the way the interface asks an operator to write one: what it does, and *when to use
# it*. The model reads this to decide whether to call the tool at all, so a description that
# only names the endpoint is a tool the agent never reaches for.
TOOL_DESCRIPTION = (
    "Reads the current temperature at a coordinate. Use it whenever the answer depends on "
    "the weather right now — not for forecasts, which it does not return."
)

DOCUMENT_BODY = """# Restarting the worker

The worker executes runs and ingests documents. Restart it when a run has been `running`
for longer than its soft time limit and nothing is in the log.

    docker compose restart worker

A run left behind by a worker that died is swept by the tick within two soft time limits
and ends as `failed` with `worker_lost`. A document in the same state is swept the same
way, and can be read again from the file already stored — there is no need to upload it
a second time.
"""


async def _seed() -> None:
    settings = get_settings()
    async with get_session_factory()() as session:
        workspace = await _find(session, WorkspaceRow, WorkspaceRow.id == DEFAULT_WORKSPACE_ID)
        if workspace is None:
            workspace = WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default Workspace",
                status="active",
            )
            session.add(workspace)
            await session.flush()
            logger.info("seed.workspace_created", slug=DEFAULT_WORKSPACE_SLUG)

        tool = await _find(session, ToolRow, ToolRow.name == TOOL_NAME)
        if tool is None:
            tool = ToolRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                kind="http",
                name=TOOL_NAME,
                description=TOOL_DESCRIPTION,
                input_schema=TOOL_SCHEMA,
                config=TOOL_CONFIG,
                enabled=True,
            )
            session.add(tool)
            await session.flush()
            logger.info("seed.tool_created", name=TOOL_NAME)

        agent = await _find(session, AgentRow, AgentRow.name == AGENT_NAME)
        if agent is None:
            agent = AgentRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                name=AGENT_NAME,
                objective=(
                    "Answer questions about current conditions at a place. Look the "
                    "temperature up rather than guessing it, say which coordinate you used, "
                    "and stop once you have answered."
                ),
                # Left unset so the deployment's own DEFAULT_PROVIDER and DEFAULT_MODEL apply.
                # A seed that pinned a model would create an agent that fails on the first run
                # of any deployment holding the other vendor's key.
                provider=settings.default_provider,
                model=settings.default_model,
            )
            agent.tools = [tool]
            session.add(agent)
            await session.flush()
            logger.info("seed.agent_created", name=AGENT_NAME)

        base = await _find(session, KnowledgeBaseRow, KnowledgeBaseRow.name == BASE_NAME)
        if base is None:
            base = KnowledgeBaseRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                name=BASE_NAME,
                description=(
                    "Operational runbooks: how to restart a service and what to do about a "
                    "run or a document that is stuck."
                ),
                embedding_provider=settings.default_embedding_provider,
                embedding_model=settings.default_embedding_model,
                embedding_dim=dimensions_of(
                    settings.default_embedding_provider, settings.default_embedding_model
                ),
            )
            session.add(base)
            await session.flush()
            logger.info("seed.base_created", name=BASE_NAME)

        # The two agents of the delegation, after the base because the subagent holds it. A
        # coordinator that can look the weather up itself and hands the documentation to
        # somebody who can read it is the smallest arrangement in which delegation is the
        # right answer rather than an extra hop: the two halves need different capabilities,
        # and §3.5.4's context isolation means the coordinator never pays for the passages.
        subagent = await _find(session, AgentRow, AgentRow.name == SUBAGENT_NAME)
        if subagent is None:
            subagent = AgentRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                name=SUBAGENT_NAME,
                objective=(
                    "Answer from the operational documentation. Search it before answering, "
                    "quote the document you took the answer from, and say plainly when it "
                    "does not cover the question rather than filling the gap."
                ),
                provider=settings.default_provider,
                model=settings.default_model,
            )
            subagent.knowledge_bases = [base]
            session.add(subagent)
            await session.flush()
            logger.info("seed.agent_created", name=SUBAGENT_NAME)

        coordinator = await _find(session, AgentRow, AgentRow.name == COORDINATOR_NAME)
        if coordinator is None:
            coordinator = AgentRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                name=COORDINATOR_NAME,
                objective=(
                    "Brief the on-call operator. Look the weather up yourself, and hand "
                    "anything the runbooks answer to the agent that can read them. Say which "
                    "part of the answer came from where."
                ),
                provider=settings.default_provider,
                model=settings.default_model,
            )
            coordinator.tools = [tool]
            coordinator.subagents = [
                AgentSubagentRow(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    subagent_id=subagent.id,
                    alias=SUBAGENT_ALIAS,
                    task_hint=SUBAGENT_TASK_HINT,
                )
            ]
            session.add(coordinator)
            await session.flush()
            logger.info("seed.coordinator_created", name=COORDINATOR_NAME, subagent=SUBAGENT_NAME)

        document = await _find(session, DocumentRow, DocumentRow.filename == DOCUMENT_NAME)
        if document is None:
            data = DOCUMENT_BODY.encode()
            # The file first, then the row, for the reason the upload route gives: a row
            # pointing at a file that was never written fails ingestion for a missing file,
            # which is worse to debug than a file with no row.
            path = await LocalStorage(settings.knowledge_storage_root).write(data, suffix=".md")
            document = DocumentRow(
                workspace_id=DEFAULT_WORKSPACE_ID,
                knowledge_base_id=base.id,
                filename=DOCUMENT_NAME,
                content_type="text/markdown",
                size_bytes=len(data),
                storage_path=path,
                status=str(DocumentStatus.PENDING),
            )
            session.add(document)
            await session.flush()
            logger.info("seed.document_created", filename=DOCUMENT_NAME)
            queued = document.id
        else:
            queued = None

        trigger = await _find(session, TriggerRow, TriggerRow.name == TRIGGER_NAME)
        if trigger is None:
            session.add(
                TriggerRow(
                    workspace_id=DEFAULT_WORKSPACE_ID,
                    name=TRIGGER_NAME,
                    type="cron",
                    agent_id=agent.id,
                    input_template="What is the weather in Belo Horizonte right now?",
                    cron_expression="0 7 * * *",
                    timezone="America/Sao_Paulo",
                    # **Disabled.** See the module docstring: phases 2 and 3 each lost a day's
                    # quota to a schedule left running, and a seed that fires on somebody
                    # else's machine repeats that on their bill.
                    enabled=False,
                )
            )
            logger.info("seed.trigger_created", name=TRIGGER_NAME, enabled=False)

        await session.commit()

    if queued is not None:
        # After the commit, so the worker cannot read a document that does not exist yet.
        # Failure here is reported and not raised: the row is stored and the file is written,
        # and "read again" on the screen is the whole repair.
        try:
            from enxame.tasks.ingestion import ingest_document_task

            ingest_document_task.delay(str(queued))
        except Exception:
            logger.warning("seed.ingestion_not_queued", document_id=str(queued), exc_info=True)


async def _find(session: AsyncSession, entity: type[Any], condition: Any) -> Any:
    """The one row matching, or ``None`` — which is how every step here stays idempotent."""
    result = await session.execute(select(entity).where(condition))
    return result.scalars().first()


def main() -> None:
    """The entry point ``make seed`` runs."""

    async def run() -> None:
        try:
            await _seed()
        finally:
            await dispose_engine()

    asyncio.run(run())
    logger.info("seed.done")


if __name__ == "__main__":
    main()
