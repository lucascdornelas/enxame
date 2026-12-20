"""What this deployment can build a knowledge base on.

The sibling of ``routes.providers``, and it exists for the reason that one does: without it
the base form has to hard-code a list, and a deployment that configured no OpenAI key would
still show the option — which the operator picks, and which ``create_base`` then refuses for
a choice the interface itself offered.

It also closes something narrower. ``EMBEDDING_PROVIDERS`` has offered four models since
Phase 3 and no screen could see them, so ``DEFAULT_EMBEDDING_MODEL`` was in practice the only
model any base could be created on — D10 permits a local base and a hosted one side by side,
and that permission existed only on paper.

No session dependency: the answer is the registry in ``adapters.embedders`` crossed with the
environment, computed per request so a container restarted with a key added starts
advertising it without anyone having to know a cache exists.
"""

from __future__ import annotations

from fastapi import APIRouter

from enxame.adapters.embedders import EMBEDDING_PROVIDERS, configured_embedding_providers
from enxame.api.deps import RequireViewerDep
from enxame.api.schemas import EmbeddingModelOut, EmbeddingProviderList, EmbeddingProviderOut
from enxame.config import get_settings

router = APIRouter(prefix="/embedding-providers", tags=["knowledge"])


@router.get("", response_model=EmbeddingProviderList)
async def list_embedding_providers(_auth: RequireViewerDep) -> EmbeddingProviderList:
    """Every supported embedding provider, its models, and whether this deployment holds a key."""
    settings = get_settings()
    available = configured_embedding_providers(settings)
    return EmbeddingProviderList(
        default_provider=settings.default_embedding_provider,
        default_model=settings.default_embedding_model,
        items=[
            EmbeddingProviderOut(
                name=name,
                configured=name in available,
                key_env_var=spec.key_env_var,
                default_model=spec.default_model,
                # Sorted for the reason the provider list is sorted: ``models`` is a mapping
                # and its order is the order somebody happened to type the entries in, so an
                # unsorted select would reorder itself between releases.
                models=[
                    EmbeddingModelOut(name=model, dimensions=width)
                    for model, width in sorted(spec.models.items())
                ],
            )
            for name, spec in sorted(EMBEDDING_PROVIDERS.items())
        ],
    )
