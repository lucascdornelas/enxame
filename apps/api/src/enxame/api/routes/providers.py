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

from fastapi import APIRouter

from enxame.adapters.chat_models import PROVIDERS, configured_providers
from enxame.api.schemas import ProviderList, ProviderOut
from enxame.config import get_settings

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=ProviderList)
async def list_providers() -> ProviderList:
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
