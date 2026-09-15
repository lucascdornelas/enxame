"""The Celery task that processes an inbound channel message and executes the agent.

Pipeline:
1. Loads the inbound ``ThreadMessageRow``, ``ThreadRow``, ``ChannelRow``, and ``AgentRow``.
2. Loads recent conversational turns from ``ThreadRepository.list_messages`` and formats them
   as LangChain messages (``HumanMessage``, ``AIMessage``, ``SystemMessage``).
3. Creates a ``RunRow`` linked to the agent and workspace.
4. Executes the agent via ``RunExecutor`` and ``LangGraphRuntime`` with the full conversation
   history passed to the model.
5. Records the agent's text response as an ``outbound`` message in ``thread_messages``.
6. Dispatches the outbound response to the customer via the channel provider's adapter
   (WhatsApp Cloud API or Telegram Bot API).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import structlog
from celery.exceptions import SoftTimeLimitExceeded
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from enxame.adapters.embedders import build_embedder
from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.adapters.redis_bus import RedisEventBus
from enxame.adapters.tool_dispatch import build_dispatcher
from enxame.adapters.tracing import build_callbacks
from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.db.models import ChannelRow, RunRow, ThreadMessageRow, ThreadRow
from enxame.db.repositories import AgentRepository, ThreadRepository
from enxame.domain.models import (
    AGENT_ACTIVE,
    ChannelStatus,
    ChannelType,
    MessageDirection,
    MessageRole,
)
from enxame.domain.protocols import AgentRuntime, EventBus
from enxame.services.channel_egress import WhatsAppWindowExpiredError, dispatch_channel_message
from enxame.services.db_contact_memory_store import DbContactMemoryStore
from enxame.services.db_knowledge_search import DbChunkSearch
from enxame.services.db_run_store import DbRunStore
from enxame.services.db_step_reader import DbStepReader
from enxame.services.knowledge import KnowledgeSearcher
from enxame.services.run_executor import RunExecutor
from enxame.tasks.celery_app import PROCESS_CHANNEL_MESSAGE_TASK, celery_app

logger = structlog.get_logger(__name__)

RETRY_FOR = (SQLAlchemyError, RedisError, OSError)


def _format_history_messages(
    rows: list[ThreadMessageRow], current_inbound_id: uuid.UUID, current_content: str
) -> list[BaseMessage]:
    """Convert stored thread messages into LangChain message objects oldest-first."""
    messages: list[BaseMessage] = []
    for row in rows:
        if row.direction == str(MessageDirection.INBOUND) or row.role == str(MessageRole.USER):
            messages.append(HumanMessage(content=row.content))
        elif row.direction == str(MessageDirection.OUTBOUND) or row.role == str(
            MessageRole.ASSISTANT
        ):
            messages.append(AIMessage(content=row.content))
        elif row.role == str(MessageRole.SYSTEM):
            messages.append(SystemMessage(content=row.content))

    # If the current inbound turn was not in the loaded window, ensure it is appended
    if not any(row.id == current_inbound_id for row in rows):
        messages.append(HumanMessage(content=current_content))
    return messages


async def _process_channel_message(
    message_id: str,
    *,
    session_factory: Any | None = None,
    runtime: AgentRuntime | None = None,
    bus: EventBus | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    factory = session_factory or get_session_factory()
    try:
        async with factory() as session:
            # 1. Load inbound message
            inbound_uuid = uuid.UUID(message_id)
            stmt = select(ThreadMessageRow).where(ThreadMessageRow.id == inbound_uuid)
            result = await session.execute(stmt)
            inbound_msg = result.scalars().first()
            if inbound_msg is None:
                logger.warning("channel_message.not_found", message_id=message_id)
                return
            if inbound_msg.direction != str(MessageDirection.INBOUND):
                logger.warning("channel_message.not_inbound", message_id=message_id)
                return
            if inbound_msg.run_id is not None:
                # Check if a completed run and outbound turn already exist
                run_row = await session.get(RunRow, inbound_msg.run_id)
                if run_row is not None and run_row.status == "succeeded":
                    out_stmt = select(ThreadMessageRow).where(
                        ThreadMessageRow.thread_id == inbound_msg.thread_id,
                        ThreadMessageRow.run_id == run_row.id,
                        ThreadMessageRow.direction == str(MessageDirection.OUTBOUND),
                    )
                    out_res = await session.execute(out_stmt)
                    if out_res.scalars().first() is not None:
                        logger.info(
                            "channel_message.already_processed",
                            message_id=message_id,
                            run_id=str(inbound_msg.run_id),
                        )
                        return

            # 2. Load thread & channel
            thread = await session.get(ThreadRow, inbound_msg.thread_id)
            if thread is None:
                logger.warning(
                    "channel_message.thread_not_found", thread_id=str(inbound_msg.thread_id)
                )
                return

            channel = await session.get(ChannelRow, inbound_msg.channel_id)
            if channel is None or channel.status != str(ChannelStatus.ACTIVE):
                logger.warning(
                    "channel_message.channel_inactive", channel_id=str(inbound_msg.channel_id)
                )
                return
            if channel.agent_id is None:
                logger.warning("channel_message.no_agent", channel_id=str(inbound_msg.channel_id))
                return

            # 3. Load agent
            agent = await AgentRepository(session).get_domain(channel.agent_id)
            if agent is None or agent.status != AGENT_ACTIVE:
                logger.warning("channel_message.agent_not_active", agent_id=str(channel.agent_id))
                return

            # 4. Fetch thread history
            thread_repo = ThreadRepository(session)
            history_rows = await thread_repo.list_messages(thread.id, limit=20)
            langchain_messages = _format_history_messages(
                history_rows, inbound_msg.id, inbound_msg.content
            )

            # 5. Create run row
            from enxame.db.repositories import RunRepository

            run_repo = RunRepository(session)
            run = await run_repo.create(
                agent_id=uuid.UUID(str(agent.id)),
                input_text=inbound_msg.content,
                workspace_id=channel.workspace_id,
            )
            inbound_msg.run_id = run.id
            await session.commit()

            # 6. Execute agent
            if runtime is None:
                dispatcher = build_dispatcher(DbStepReader(factory))
                settings = get_settings()
                searcher = KnowledgeSearcher(
                    chunks=DbChunkSearch(factory),
                    embedder_for=lambda provider, model: build_embedder(provider, model, settings),
                )
                contact_store = DbContactMemoryStore(factory)
                agent_runtime: AgentRuntime = LangGraphRuntime(
                    dispatcher=dispatcher,
                    searcher=searcher,
                    callbacks=build_callbacks(settings),
                    contact_memory_writer=contact_store,
                    contact_memory_store=contact_store,
                )
            else:
                agent_runtime = runtime

            event_bus = bus or RedisEventBus()
            try:
                store = DbRunStore(session)
                executor = RunExecutor(
                    store=store,
                    bus=event_bus,
                    runtime=agent_runtime,
                    soft_time_limit_exceptions=(SoftTimeLimitExceeded,),
                )
                await executor.execute(
                    str(run.id),
                    messages=langchain_messages,
                    external_contact_id=thread.external_contact_id,
                    channel_id=channel.id,
                )
            finally:
                if bus is None and hasattr(event_bus, "close"):
                    await event_bus.close()

            # 7. Record outbound turn
            output_text = agent_runtime.final_output
            if not output_text:
                logger.warning("channel_message.empty_output", run_id=str(run.id))
                return

            outbound_msg, _ = await thread_repo.add_message(
                thread_id=thread.id,
                workspace_id=channel.workspace_id,
                channel_id=channel.id,
                direction=MessageDirection.OUTBOUND,
                external_message_id=str(uuid.uuid4()),
                role=MessageRole.ASSISTANT,
                content=output_text,
                run_id=run.id,
            )
            await session.commit()

            # 8. Dispatch outbound turn to channel
            recipient_id = thread.external_contact_id
            if channel.type == str(ChannelType.INTERCOM):
                recipient_id = (thread.contact_metadata or {}).get(
                    "conversation_id"
                ) or recipient_id

            try:
                external_id = await dispatch_channel_message(
                    channel=channel,
                    recipient=recipient_id,
                    text=output_text,
                    last_inbound_at=inbound_msg.created_at,
                    client=http_client,
                )
                if external_id:
                    outbound_msg.external_message_id = external_id
                    await session.commit()
            except WhatsAppWindowExpiredError as exc:
                # Permanent refusal: Meta rejects free-form text outside 24h of customer's turn
                logger.warning(
                    "channel_message.whatsapp_window_expired",
                    channel_id=str(channel.id),
                    recipient=recipient_id,
                    error=str(exc),
                )
            except Exception as exc:
                logger.exception(
                    "channel_message.dispatch_failed",
                    channel_id=str(channel.id),
                    recipient=recipient_id,
                    error=str(exc),
                )
                raise
    finally:
        if session_factory is None:
            await dispose_engine()


@celery_app.task(
    name=PROCESS_CHANNEL_MESSAGE_TASK,
    autoretry_for=RETRY_FOR,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def process_channel_message(message_id: str) -> None:
    """Execute the agent on a received channel message and dispatch the reply."""
    logger.info("channel_message.task_received", message_id=message_id)
    asyncio.run(_process_channel_message(message_id))
