"""Construction of an embedder from a knowledge base's configuration.

One registry entry per provider, the same shape ``chat_models`` uses and for the same
reasons: what differs between providers lives in the entry, and the interface offers only
what this deployment can actually call.

**The model is per base, not per deployment** (§4.5, D10). A private base on the local model
can sit beside a higher-precision one on a hosted provider. The cost is that the vector width
varies, which is why ``models`` maps a model to its dimension and why that number decides the
``chunks_<dim>`` table the vectors land in.

**The local provider needs no credential**, and that is the point of shipping it: a
deployment holding no key at all can still build a base and search it. ``openai`` is the
only entry with a ``key_setting``, and it is refused where a base is *registered* rather
than when its first document is ingested — the other way round, the failure lands in a
worker minutes later, against a file the operator has already uploaded.

**Upgrading fastembed can invalidate a base.** The library warns, on loading the local model
below, that it now mean-pools where it once took the CLS embedding — the same text embeds to
a different vector than it did under an earlier release. §4.5 already treats *changing a
base's model* as destructive and requiring reprocessing; this is the same hazard arriving
from a direction nobody looks at, because it comes with a dependency bump rather than with a
form. A base whose vectors were written under one version and searched under another ranks
by distances that are not comparable, and nothing fails: the answers just get worse. Treat a
fastembed major upgrade as a reprocess of every local base.

**Sources.** fastembed's own ``TextEmbedding.list_supported_models()``, read 2026-08-13;
OpenAI's embeddings documentation for the hosted widths.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from enxame.config import Settings, get_settings
from enxame.domain.protocols import Embedder

if TYPE_CHECKING:  # pragma: no cover - annotations are strings in this module
    from openai import AsyncOpenAI

FASTEMBED = "fastembed"
OPENAI = "openai"

# The local default.
#
# **Not** the ``intfloat/multilingual-e5-small`` the design names (§4.5): fastembed does not
# ship it — its E5 entry is ``multilingual-e5-large``, at 1024 dimensions and 2.2 GB, which
# is neither a width this schema stores nor a download to bake into an image. This model
# keeps both properties the design actually argued for — 384 dimensions, and multilingual
# rather than English-only, because the expected content is largely Portuguese — at 0.22 GB.
LOCAL_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# What to prepend to each side of a search, per model. Absent means the model wants nothing.
#
# The default is *no prefix*, deliberately rather than by omission. Applying one to a model
# that was not trained for it embeds a literal word into every vector in the base — with no
# error, and visible only as answers that are slightly worse than they should be. This table
# is where a model that does want them is declared, and adding one is an entry rather than a
# change at every call site.
PREFIXES: Mapping[str, tuple[str, str]] = {
    # E5 is trained with these exact markers; omitting them degrades retrieval silently and
    # is the most common mistake made with the family (§5.4.2).
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
}


class UnsupportedEmbeddingProviderError(Exception):
    """The base names an embedding provider this version has no entry for."""


class EmbeddingModelNotSupportedError(Exception):
    """The provider is supported, but does not offer the model named."""


class EmbeddingProviderNotConfiguredError(Exception):
    """The provider is supported, but this deployment holds no key for it."""


def _build_fastembed(model: str, dimensions: int, key: str | None) -> Embedder:
    return FastEmbedEmbedder(model=model, dimensions=dimensions)


def _build_openai(model: str, dimensions: int, key: str | None) -> Embedder:
    return OpenAIEmbedder(model=model, dimensions=dimensions, api_key=key or "")


@dataclass(frozen=True)
class EmbeddingProviderSpec:
    """Everything about an embedding provider the rest of the system must not know.

    ``key_setting`` is ``None`` for a provider that runs locally — the one thing that
    separates the two entries below, and the reason a keyless deployment still has search.
    """

    key_setting: str | None
    default_model: str
    # Model to the width it produces. The width is not a detail: it selects the table.
    models: Mapping[str, int]
    build: Callable[[str, int, str | None], Embedder]

    @property
    def key_env_var(self) -> str | None:
        return self.key_setting.upper() if self.key_setting else None


EMBEDDING_PROVIDERS: Mapping[str, EmbeddingProviderSpec] = {
    FASTEMBED: EmbeddingProviderSpec(
        key_setting=None,
        default_model=LOCAL_MODEL,
        models={
            LOCAL_MODEL: 384,
            # English-only, and offered because a base whose content is English gets better
            # results from it than from the multilingual default.
            "BAAI/bge-small-en-v1.5": 384,
            "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 768,
        },
        build=_build_fastembed,
    ),
    OPENAI: EmbeddingProviderSpec(
        key_setting="openai_api_key",
        default_model="text-embedding-3-small",
        models={"text-embedding-3-small": 1536},
        build=_build_openai,
    ),
}

SUPPORTED_EMBEDDING_PROVIDERS = frozenset(EMBEDDING_PROVIDERS)


def embedding_spec(provider: str) -> EmbeddingProviderSpec:
    spec = EMBEDDING_PROVIDERS.get(provider)
    if spec is None:
        raise UnsupportedEmbeddingProviderError(
            f"embedding provider not supported in this version: {provider}"
        )
    return spec


def dimensions_of(provider: str, model: str) -> int:
    """The width this model produces, which is also the table its vectors go to."""
    spec = embedding_spec(provider)
    dimensions = spec.models.get(model)
    if dimensions is None:
        raise EmbeddingModelNotSupportedError(
            f"{provider} does not offer the model {model} "
            f"(offered: {', '.join(sorted(spec.models))})"
        )
    return dimensions


def _configured_key(spec: EmbeddingProviderSpec, settings: Settings) -> str | None:
    """The deployment's key, or ``None``. A blank value counts as absent.

    ``OPENAI_API_KEY=`` left unfilled in a copied `.env` is a line somebody meant to
    complete, and treating it as configured offers the provider and then fails at the first
    call with whatever the vendor's client says about an empty credential.
    """
    if spec.key_setting is None:
        return None
    secret = getattr(settings, spec.key_setting, None)
    if secret is None:
        return None
    return secret.get_secret_value().strip() or None


def configured_embedding_providers(settings: Settings | None = None) -> frozenset[str]:
    """Which providers this deployment can be asked to embed with.

    A local provider is always in: there is nothing to configure. That is what keeps
    knowledge available to a deployment that set no credentials at all.
    """
    resolved = settings or get_settings()
    return frozenset(
        name
        for name, spec in EMBEDDING_PROVIDERS.items()
        if spec.key_setting is None or _configured_key(spec, resolved) is not None
    )


def build_embedder(provider: str, model: str, settings: Settings | None = None) -> Embedder:
    """The embedder for this base, or a refusal naming what is missing."""
    spec = embedding_spec(provider)
    dimensions = dimensions_of(provider, model)

    key = None
    if spec.key_setting is not None:
        key = _configured_key(spec, settings or get_settings())
        if key is None:
            raise EmbeddingProviderNotConfiguredError(
                f"embedding provider not configured in this deployment: {provider} "
                f"(set {spec.key_env_var})"
            )

    return spec.build(model, dimensions, key)


class FastEmbedEmbedder:
    """Embeddings from a local ONNX model — no credential, and no network once cached.

    The import and the model load are both deferred to first use, for the reason
    ``ProviderSpec.build`` defers its SDK import: ``onnxruntime`` is a large native
    dependency, and the API process answers ``/health`` and every tool route without ever
    embedding anything. Loading it at import would put it in the process whose job is to
    report what is broken.

    Encoding is CPU-bound and synchronous, so it runs on a worker thread. Left on the event
    loop it would block every other request in the process for the length of a batch.
    """

    def __init__(self, *, model: str, dimensions: int, encoder: Any | None = None) -> None:
        self._model = model
        self.dimensions = dimensions
        # Injected only by tests. Loading real weights to prove a prefix was prepended would
        # put a 200 MB download in the default test suite.
        self._encoder = encoder
        self._query_prefix, self._passage_prefix = PREFIXES.get(model, ("", ""))

    def _loaded(self) -> Any:
        if self._encoder is None:
            from fastembed import TextEmbedding

            # Reads ``FASTEMBED_CACHE_PATH`` from the environment, which the image sets to a
            # directory the model was downloaded into at build time — see the Dockerfile.
            # Without that, the first ingestion silently stalls on a download.
            self._encoder = TextEmbedding(model_name=self._model)
        return self._encoder

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            # A document that extracted to no text is legitimate, and a hosted provider
            # answers 400 for an empty batch. Answering here keeps both paths the same.
            return []
        return await self._encode([f"{self._passage_prefix}{text}" for text in texts])

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._encode([f"{self._query_prefix}{text}"])
        return vectors[0]

    async def _encode(self, prepared: list[str]) -> list[list[float]]:
        def run() -> list[list[float]]:
            # ``embed`` yields numpy arrays; the list conversion is what keeps numpy from
            # crossing this boundary — everything above stores and compares plain floats.
            return [[float(value) for value in vector] for vector in self._loaded().embed(prepared)]

        return await asyncio.to_thread(run)


class OpenAIEmbedder:
    """Embeddings from OpenAI's hosted models.

    The SDK directly rather than through LangChain: what is needed is one call that turns
    texts into vectors, with no loop, no tools and no message format — and the wrapper would
    be a dependency and a layer over a single HTTP request.
    """

    def __init__(
        self, *, model: str, dimensions: int, api_key: str, client: Any | None = None
    ) -> None:
        self._model = model
        self.dimensions = dimensions
        self._api_key = api_key
        self._client = client

    def _connected(self) -> AsyncOpenAI:
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=self._api_key)
        return self._client

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return await self._embed(texts)

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._embed([text])
        return vectors[0]

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        # ``dimensions`` is sent rather than left to the model's default. The width this
        # deployment stores is fixed by the column, and asking for it makes a mismatch a
        # rejected request instead of a row the INSERT refuses after the whole document has
        # been embedded and paid for.
        response = await self._connected().embeddings.create(
            model=self._model, input=texts, dimensions=self.dimensions
        )
        # Ordered by the provider to match the input; the caller zips these against the
        # chunks they came from, so the order is the alignment.
        return [list(item.embedding) for item in response.data]
