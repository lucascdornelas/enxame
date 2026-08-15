"""`GET /embedding-providers` — what this deployment can build a knowledge base on.

The gap this closes was the third item on the Phase 3 verification's list. `EMBEDDING_PROVIDERS`
has offered four models since that phase — three local and one hosted — and the interface had
no way to see them, so `DEFAULT_EMBEDDING_MODEL` was the only model any base could be created
on. D10 permits a local base and a hosted one side by side; without this route that permission
existed only on paper.

Shaped exactly like `/providers`, including the decision to list what is *not* configured: an
operator who cannot find OpenAI in a shorter list has nowhere to read why.
"""

from __future__ import annotations

from types import ModuleType

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.config import get_settings


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=api.create_app()), base_url="http://test")


async def test_the_local_provider_is_always_available(api: ModuleType) -> None:
    """There is nothing to configure for it, and that is what keeps knowledge reachable on a
    deployment that set no credentials at all."""
    async with client(api) as http:
        response = await http.get("/api/v1/embedding-providers")

    assert response.status_code == 200
    fastembed = next(item for item in response.json()["items"] if item["name"] == "fastembed")
    assert fastembed["configured"] is True
    assert fastembed["key_env_var"] is None


async def test_a_provider_with_no_key_is_listed_and_marked(api: ModuleType) -> None:
    """Listed rather than filtered out, like `/providers`: the question an operator has is
    "why can I not pick OpenAI?", and a shorter list answers it nowhere."""
    async with client(api) as http:
        openai = next(
            item
            for item in (await http.get("/api/v1/embedding-providers")).json()["items"]
            if item["name"] == "openai"
        )

    assert openai["configured"] is False
    assert openai["key_env_var"] == "OPENAI_API_KEY"


async def test_a_key_that_is_set_makes_the_provider_available(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    get_settings.cache_clear()

    async with client(api) as http:
        openai = next(
            item
            for item in (await http.get("/api/v1/embedding-providers")).json()["items"]
            if item["name"] == "openai"
        )

    assert openai["configured"] is True


async def test_each_model_carries_the_width_it_produces(api: ModuleType) -> None:
    """The dimension is not decoration: it selects the chunk table, and it is why two bases
    on different models cannot be searched together. The form shows it so the choice is made
    with the consequence visible."""
    async with client(api) as http:
        fastembed = next(
            item
            for item in (await http.get("/api/v1/embedding-providers")).json()["items"]
            if item["name"] == "fastembed"
        )

    widths = {model["name"]: model["dimensions"] for model in fastembed["models"]}
    assert widths["BAAI/bge-small-en-v1.5"] == 384
    assert widths["sentence-transformers/paraphrase-multilingual-mpnet-base-v2"] == 768


async def test_the_models_are_in_a_stable_order(api: ModuleType) -> None:
    """A select that reorders itself between releases is one an operator cannot learn."""
    async with client(api) as http:
        items = (await http.get("/api/v1/embedding-providers")).json()["items"]

    assert [item["name"] for item in items] == sorted(item["name"] for item in items)
    for item in items:
        names = [model["name"] for model in item["models"]]
        assert names == sorted(names)


async def test_the_deployment_default_is_published(api: ModuleType) -> None:
    """What a fresh form starts on. Read per request rather than hard-coded, for the reason
    `/providers` gives: an operator who sets `DEFAULT_EMBEDDING_MODEL` and watches bases come
    out on another has no way to tell where the substitution happened."""
    async with client(api) as http:
        body = (await http.get("/api/v1/embedding-providers")).json()

    assert body["default_provider"] == "fastembed"
    assert body["default_model"].endswith("MiniLM-L12-v2")
