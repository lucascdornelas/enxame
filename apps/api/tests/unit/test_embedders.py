"""Tests for turning a base's embedding configuration into something that can embed.

No model is loaded and no provider is contacted: the encoder and the client are injected,
which is the whole reason both take one. Loading ONNX weights to prove a prefix was prepended
would put a 200 MB download in ``make test``.

The prefix is the subject of half this file, and it is worth saying why so much attention
goes to a string. Whether a model wants its queries and its passages marked differently is a
property of the *model*, it degrades quality silently when got wrong — no error, just worse
answers — and the only place that can know is the embedder. Everything else here follows
from that: two methods rather than one, and a table rather than a flag.
"""

from __future__ import annotations

from typing import Any

import pytest

from enxame.adapters.embedders import (
    EMBEDDING_PROVIDERS,
    FASTEMBED,
    OPENAI,
    PREFIXES,
    EmbeddingModelNotSupportedError,
    EmbeddingProviderNotConfiguredError,
    FastEmbedEmbedder,
    OpenAIEmbedder,
    UnsupportedEmbeddingProviderError,
    build_embedder,
    configured_embedding_providers,
    dimensions_of,
)
from enxame.config import get_settings
from enxame.domain.protocols import Embedder


@pytest.fixture(autouse=True)
def base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    get_settings.cache_clear()


class RecordingEncoder:
    """Stands in for a loaded fastembed model, recording exactly what it was asked to embed."""

    def __init__(self, dim: int = 4) -> None:
        self.dim = dim
        self.seen: list[str] = []

    def embed(self, documents: list[str], **kwargs: Any) -> list[list[float]]:
        self.seen.extend(documents)
        # One distinguishable vector per input, so a test can tell order from content.
        return [[float(index)] * self.dim for index, _ in enumerate(documents)]


class RecordingOpenAI:
    """The two attributes of the SDK this adapter touches, and nothing else."""

    def __init__(self, dim: int = 4) -> None:
        self.dim = dim
        self.calls: list[dict[str, Any]] = []
        self.embeddings = self

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        vectors = [[float(index)] * self.dim for index, _ in enumerate(kwargs["input"])]
        return type(
            "Response",
            (),
            {"data": [type("Item", (), {"embedding": vector})() for vector in vectors]},
        )()


def a_fastembed(model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"):
    encoder = RecordingEncoder()
    return FastEmbedEmbedder(model=model, dimensions=4, encoder=encoder), encoder


def an_openai(model: str = "text-embedding-3-small"):
    client = RecordingOpenAI()
    return OpenAIEmbedder(model=model, dimensions=4, api_key="sk-x", client=client), client


# --- The protocol ------------------------------------------------------------------


@pytest.mark.parametrize("factory", [a_fastembed, an_openai])
def test_both_implementations_satisfy_the_protocol(factory) -> None:
    """Nothing imports ``Embedder``, so drift between it and an implementation is invisible.

    ``runtime_checkable`` only asks whether the attributes exist, which is exactly the check
    that would otherwise be made by a worker failing mid-ingestion.
    """
    embedder, _ = factory()

    assert isinstance(embedder, Embedder)


@pytest.mark.parametrize("factory", [a_fastembed, an_openai])
async def test_one_vector_comes_back_per_passage_in_order(factory) -> None:
    """Order is load-bearing: the caller zips these against the chunks they came from.

    Reordered, every chunk in the document is stored under another chunk's meaning — and
    nothing fails. The base simply answers unrelated passages for ever.
    """
    embedder, _ = factory()

    vectors = await embedder.embed_passages(["first", "second", "third"])

    assert [vector[0] for vector in vectors] == [0.0, 1.0, 2.0]
    assert all(len(vector) == embedder.dimensions for vector in vectors)


@pytest.mark.parametrize("factory", [a_fastembed, an_openai])
async def test_a_query_comes_back_as_one_vector_rather_than_a_list_of_one(factory) -> None:
    embedder, _ = factory()

    vector = await embedder.embed_query("where is order 42?")

    assert len(vector) == embedder.dimensions
    assert isinstance(vector[0], float)


@pytest.mark.parametrize("factory", [a_fastembed, an_openai])
async def test_embedding_nothing_asks_the_model_nothing(factory) -> None:
    """An empty batch is a legitimate call — a document that extracted to no text.

    Passed through, a hosted provider answers 400 for an empty ``input`` and the ingestion
    fails on a file whose only fault is being empty.
    """
    embedder, recorder = factory()

    assert await embedder.embed_passages([]) == []
    assert recorder.seen == [] if hasattr(recorder, "seen") else recorder.calls == []


# --- The prefixes ------------------------------------------------------------------


async def test_a_model_that_wants_prefixes_gets_them_on_both_sides() -> None:
    """The E5 convention, and the failure it prevents.

    E5 models are trained with ``query: `` on the question and ``passage: `` on the text
    being searched. Omitting them does not raise — it silently returns worse matches, which
    is the most expensive kind of wrong for a search nobody can see the inside of.
    """
    encoder = RecordingEncoder()
    embedder = FastEmbedEmbedder(
        model="intfloat/multilingual-e5-large", dimensions=4, encoder=encoder
    )

    await embedder.embed_passages(["the worker restarts nightly"])
    await embedder.embed_query("when does the worker restart?")

    assert encoder.seen == [
        "passage: the worker restarts nightly",
        "query: when does the worker restart?",
    ]


async def test_the_two_sides_are_marked_differently_rather_than_the_same() -> None:
    """The reason the protocol has two methods and not one.

    With a single ``embed``, the prefix becomes the caller's job — and the caller is the
    ingestion pipeline on one side and the search tool on the other, which is exactly how
    one of the two ends up forgetting.
    """
    encoder = RecordingEncoder()
    embedder = FastEmbedEmbedder(
        model="intfloat/multilingual-e5-large", dimensions=4, encoder=encoder
    )

    await embedder.embed_passages(["same words"])
    await embedder.embed_query("same words")

    assert encoder.seen[0] != encoder.seen[1]


async def test_a_model_with_no_convention_is_left_alone() -> None:
    """The default is no prefix, and that is deliberate rather than an omission.

    The shipped local model is not from the E5 family and expects none. Applying one anyway
    would embed a literal word into every vector in the base — again with no error, and
    again visible only as answers that are slightly worse than they should be.
    """
    embedder, encoder = a_fastembed()

    await embedder.embed_passages(["the worker restarts nightly"])
    await embedder.embed_query("when does the worker restart?")

    assert encoder.seen == ["the worker restarts nightly", "when does the worker restart?"]


def test_every_prefixed_model_marks_both_sides() -> None:
    """Half a convention is worse than none: the two vectors stop being comparable."""
    for model, (query, passage) in PREFIXES.items():
        assert query and passage, model
        assert query != passage, model


# --- The registry ------------------------------------------------------------------


@pytest.mark.parametrize("provider", sorted(EMBEDDING_PROVIDERS))
def test_a_provider_offers_the_model_it_defaults_to(provider: str) -> None:
    spec = EMBEDDING_PROVIDERS[provider]

    assert spec.default_model in spec.models


@pytest.mark.parametrize("provider", sorted(EMBEDDING_PROVIDERS))
def test_every_offered_model_has_a_dimension_the_schema_can_store(provider: str) -> None:
    """The catalogue and ``chunks_<dim>`` are two lists nothing makes agree.

    A model whose width has no table is a base that accepts documents and fails at the
    INSERT — after the file was uploaded, extracted, chunked and embedded.
    """
    from enxame.db.models import EMBEDDING_DIMS

    for model, dim in EMBEDDING_PROVIDERS[provider].models.items():
        assert dim in EMBEDDING_DIMS, f"{provider}/{model} is {dim}"


def test_the_dimension_is_the_registrys_answer_rather_than_the_callers() -> None:
    assert dimensions_of(FASTEMBED, EMBEDDING_PROVIDERS[FASTEMBED].default_model) == 384
    assert dimensions_of(OPENAI, "text-embedding-3-small") == 1536


def test_a_provider_this_version_has_no_entry_for_is_refused_by_name() -> None:
    with pytest.raises(UnsupportedEmbeddingProviderError, match="cohere"):
        build_embedder("cohere", "embed-multilingual-v3")


def test_a_model_the_provider_does_not_offer_is_refused_by_name() -> None:
    """The same class of error the chat catalogue closes, in the other half of the system."""
    with pytest.raises(EmbeddingModelNotSupportedError, match="text-embedding-3-small"):
        build_embedder(FASTEMBED, "text-embedding-3-small")


def test_a_hosted_provider_with_no_key_is_refused_and_names_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused where a base is registered, not when its first document is ingested.

    The other way round, the failure lands in a worker minutes later, against a file the
    operator has already uploaded and a base that already looks configured.
    """
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()

    with pytest.raises(EmbeddingProviderNotConfiguredError, match="OPENAI_API_KEY"):
        build_embedder(OPENAI, "text-embedding-3-small")


def test_the_local_provider_needs_no_key_at_all(monkeypatch: pytest.MonkeyPatch) -> None:
    """Which is the point of shipping it: a deployment with no credential can still search."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()

    assert FASTEMBED in configured_embedding_providers()
    assert OPENAI not in configured_embedding_providers()


async def test_the_hosted_call_asks_for_the_dimension_it_will_store() -> None:
    """Sent explicitly rather than trusted to be the default.

    The provider can shorten its own vectors, and the width this deployment stores is fixed
    by the column. Asking for it makes a mismatch a rejected request rather than a row the
    INSERT refuses after the whole document has been embedded.
    """
    embedder, client = an_openai()

    await embedder.embed_passages(["something"])

    assert client.calls[0]["dimensions"] == 4
    assert client.calls[0]["model"] == "text-embedding-3-small"
