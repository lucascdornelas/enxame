"""`POST /providers/{provider}/probe` — does this key actually reach this model?

The first item on the Phase 3 verification's list, and the one that has cost a live run in
three phases running. The catalogue in `adapters.chat_models` is a hand-kept list: it says
what the *code* can ask for, and nothing anywhere says what a particular key is entitled to.
A model that is listed, offered by the form, chosen by an operator and refused by the vendor
surfaces as a 404 inside a worker, minutes later, in the vendor's words.

The verification blamed a specific entry — `gemini-3.5-pro` — and that was a misreading: no
`pro` model has ever been in `GOOGLE_MODELS`. The class of fault is real all the same, and it
cannot be fixed by editing the list, because the list cannot know what a key can reach. This
route asks.

A failed probe is a **200 carrying `reachable: false`**, not an HTTP error. Same decision as
`POST /tools/{id}/test`: the operator asked what happens when this model is called, and "the
vendor answers 404" is that answer rather than a failure to answer.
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
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=api.create_app()), base_url="http://test")


async def test_a_model_the_key_can_reach_answers_reachable(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enxame.api.routes import providers as routes

    asked: list[tuple[str, str]] = []

    async def reaches(provider: str, model: str) -> None:
        asked.append((provider, model))

    monkeypatch.setattr(routes, "probe_model", reaches)

    async with client(api) as http:
        response = await http.post(
            "/api/v1/providers/anthropic/probe", json={"model": "claude-opus-5"}
        )

    assert response.status_code == 200
    assert response.json() == {"reachable": True, "detail": None}
    assert asked == [("anthropic", "claude-opus-5")]


async def test_a_model_the_vendor_refuses_answers_with_what_it_said(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """200, not 502. The operator asked what happens when this model is called; the vendor's
    own words are the answer, and they are what makes the difference between "wrong name"
    and "your key is not entitled to this one"."""
    from enxame.api.routes import providers as routes

    async def refuses(provider: str, model: str) -> None:
        raise RuntimeError("404 NOT_FOUND: models/gemini-3.5-pro is not found for this API version")

    monkeypatch.setattr(routes, "probe_model", refuses)

    async with client(api) as http:
        response = await http.post(
            "/api/v1/providers/google/probe", json={"model": "gemini-3.5-flash"}
        )

    assert response.status_code == 200
    assert response.json()["reachable"] is False
    assert "404 NOT_FOUND" in response.json()["detail"]


async def test_a_model_outside_the_catalogue_is_refused_before_any_call(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probing is a paid request, however small. A model the catalogue never offered is
    refused here rather than spent on."""
    from enxame.api.routes import providers as routes

    called: list[str] = []
    monkeypatch.setattr(routes, "probe_model", lambda provider, model: called.append(model))

    async with client(api) as http:
        response = await http.post("/api/v1/providers/google/probe", json={"model": "gemini-9000"})

    assert response.status_code == 422
    assert response.json()["code"] == "model_not_in_catalogue"
    assert called == []


async def test_a_provider_this_version_does_not_have_is_a_422(api: ModuleType) -> None:
    async with client(api) as http:
        response = await http.post("/api/v1/providers/openai/probe", json={"model": "gpt-4"})

    assert response.status_code == 422
    assert response.json()["code"] == "provider_not_supported"


async def test_a_provider_with_no_key_says_which_variable_to_set(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The repair is a line in `.env`, which only whoever runs the deployment can add — so
    the refusal names it rather than leaving them to find it."""
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    get_settings.cache_clear()

    async with client(api) as http:
        response = await http.post(
            "/api/v1/providers/google/probe", json={"model": "gemini-3.5-flash"}
        )

    assert response.status_code == 422
    assert response.json()["code"] == "provider_not_configured"
    assert "GOOGLE_API_KEY" in response.json()["detail"]
