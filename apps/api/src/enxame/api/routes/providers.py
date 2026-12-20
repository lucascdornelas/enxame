"""What this deployment can be asked to call.

The one route here exists so the agent form offers providers that will work. Without it the
form has to hard-code a list, and a deployment that configured only Gemini still shows
Anthropic — which the operator picks, and which ``AgentCreate`` then refuses with a 422 for
a choice the interface itself offered.

No session dependency, because there is nothing stored to read: the answer is the registry
in ``adapters.chat_models`` crossed with the environment. It is computed per request rather
than cached, so a container restarted with a key added starts advertising it without anyone
having to know that a cache exists.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, status

from enxame.adapters.chat_models import (
    PROVIDERS,
    ProviderNotConfiguredError,
    UnsupportedProviderError,
    configured_providers,
    probe_model,
)
from enxame.api.deps import RequireBuilderDep, RequireViewerDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import ProbeOut, ProbeRequest, ProviderList, ProviderOut
from enxame.config import get_settings

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=ProviderList)
async def list_providers(_auth: RequireViewerDep) -> ProviderList:
    """Every supported provider, and whether this deployment holds its key."""
    settings = get_settings()
    available = configured_providers(settings)
    return ProviderList(
        default_provider=settings.default_provider,
        default_model=settings.default_model,
        items=[
            ProviderOut(
                name=name,
                configured=name in available,
                key_env_var=spec.key_env_var,
                default_model=spec.default_model,
                models=sorted(spec.models),
            )
            # Sorted so the select box does not reorder itself between deployments or
            # between releases; ``PROVIDERS`` is a dict and its order is the order somebody
            # happened to type the entries in.
            for name, spec in sorted(PROVIDERS.items())
        ],
    )


@router.post("/{provider}/probe", response_model=ProbeOut)
async def probe(provider: str, payload: ProbeRequest, _auth: RequireBuilderDep) -> ProbeOut:
    """Ask the vendor whether this deployment's key reaches this model.

    The gap a static catalogue cannot close. ``PROVIDERS`` says what the *code* can ask for;
    what a particular key is entitled to is a question only the vendor answers, and getting it
    wrong has cost a live run in three phases running — a listed model, offered by the form,
    refused with a 404 from inside a worker minutes later.

    **A refusal is a 200 carrying ``reachable: false``.** The same decision the tool test route
    makes: the operator asked what happens when this model is called, and "the vendor answers
    404" is that answer rather than a failure to answer. The 422s below are different — they
    are this deployment refusing to spend anything, before any call.

    Blind ``except`` on purpose. Every SDK under this raises its own hierarchy, the interesting
    failures are HTTP-shaped, and the message is the whole value: it is what tells an operator
    whether to fix the name or the key.
    """
    if provider not in PROVIDERS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.PROVIDER_NOT_SUPPORTED,
            f"provider not supported in this version: {provider} "
            f"(supported: {', '.join(sorted(PROVIDERS))})",
        )

    spec = PROVIDERS[provider]
    if payload.model not in spec.models:
        # Refused before anything is spent. A probe is a paid request, however small, and a
        # model this deployment would never store is not worth one.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.MODEL_NOT_IN_CATALOGUE,
            f"model not available from {provider}: {payload.model} "
            f"(offered: {', '.join(sorted(spec.models))})",
        )

    try:
        await probe_model(provider, payload.model)
    except (ProviderNotConfiguredError, UnsupportedProviderError) as exc:
        # This deployment's own refusal rather than the vendor's, and the repair is a line in
        # `.env` that only whoever runs it can add — so a 422 naming the variable, not a
        # report that the model is unreachable.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.PROVIDER_NOT_CONFIGURED, str(exc)
        ) from exc
    except Exception as exc:  # noqa: BLE001 - reporting what the vendor said is the job
        logger.info("provider.probe_failed", provider=provider, model=payload.model)
        return ProbeOut(reachable=False, detail=f"{type(exc).__name__}: {exc}")

    return ProbeOut(reachable=True)
