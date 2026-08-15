"""Langfuse, when a deployment has configured it (F4.5, D12).

**What it is for, and what it is not.** The timeline answers "what happened in *this* run" and
it does that better than any external tool could, because it is built from the same events the
run recorded. Langfuse answers a different question: how runs compare — latency per node, cost
per agent over weeks, what the prompt looked like on the runs that went well against the ones
that did not (§5.7). Neither replaces the other, and this module exists because the second
question has no answer inside this system at all.

**Optional in the way every other integration here is optional.** No keys, no tracing, no
warning on every run — the same rule ``adapters.chat_models`` applies to a provider whose key
is absent. A deployment that never sets ``LANGFUSE_PUBLIC_KEY`` never builds a handler and
never opens a socket.

**Self-hosted, never SaaS by accident.** ``LANGFUSE_HOST`` is required alongside the keys
rather than defaulting to Langfuse's cloud. CA1 says nothing leaves the operator's machine
without them choosing it, and a default host would make forgetting one line the difference
between local telemetry and every prompt this platform runs being posted to a third party.

**Failure here is never a failed run.** Tracing is a report about work; a report that can stop
the work is worse than no report. The handler is built inside a ``try`` and a failure answers
``None``, which the runtime reads as "no tracing" — the same asymmetry ``RunExecutor._publish``
states about the event bus.
"""

from __future__ import annotations

from typing import Any

import structlog

from enxame.config import Settings, get_settings

logger = structlog.get_logger(__name__)


def tracing_is_configured(settings: Settings | None = None) -> bool:
    """Whether this deployment has been told where to send traces, and with what.

    All three, because two of them are useless without the third: keys with no host would
    reach Langfuse's cloud, and a host with no keys is refused by it.
    """
    resolved = settings or get_settings()
    return bool(
        resolved.langfuse_public_key and resolved.langfuse_secret_key and resolved.langfuse_host
    )


def build_callbacks(settings: Settings | None = None) -> list[Any]:
    """The callbacks to hand LangGraph, which is an empty list unless Langfuse is configured.

    A list rather than an optional handler because that is what ``astream`` takes, and an
    empty one is exactly "no tracing" without the caller having to check anything.

    The import is inside for the reason every composition-root import in this project is
    inside: a deployment that traces nothing should not load an OpenTelemetry stack into the
    worker to discover that.
    """
    resolved = settings or get_settings()
    if not tracing_is_configured(resolved):
        return []

    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        # Configured **explicitly**, not left to the client's own environment lookup. Every
        # other credential in this system comes from ``Settings``, which also reads a `.env`
        # file that is not exported into the process — so a client reading ``os.environ``
        # would quietly disable itself on exactly the deployments that had configured it, and
        # say so in a warning nobody is watching for.
        Langfuse(
            public_key=resolved.langfuse_public_key.get_secret_value(),
            secret_key=resolved.langfuse_secret_key.get_secret_value(),
            host=resolved.langfuse_host,
        )
        return [CallbackHandler()]
    except Exception:
        # Once, and then never again for this process: a deployment with a broken Langfuse
        # install should see one line, not one per run.
        logger.warning("tracing.handler_unavailable", exc_info=True)
        return []
