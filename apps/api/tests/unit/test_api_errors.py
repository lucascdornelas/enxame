"""The refusal envelope: a stable code beside the sentence a human reads.

What is asserted here is the *shape* of a refusal, not any particular route's. Each route's
own test claims which code it answers with; this one claims that a code arrives at all, that
it arrives beside the ``detail`` clients already read, and that the vocabulary stays
machine-readable — because the web's translation table is keyed on these strings, and a code
that changes spelling is a screen that silently falls back to English.
"""

from __future__ import annotations

import re
from types import ModuleType

import pytest
from fastapi import HTTPException, status
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.errors import ApiError, ErrorCode
from enxame.config import get_settings


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client_raising(api: ModuleType, exc: Exception) -> AsyncClient:
    """The real application, with one route that raises what a test wants raised.

    Built on ``create_app`` rather than on a bare ``FastAPI``: what is being claimed is that
    the handler is *registered*, and an application assembled here would prove only that the
    handler works when someone remembers to add it.
    """
    app = api.create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise exc

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_a_refusal_carries_its_code_beside_the_sentence(api: ModuleType) -> None:
    error = ApiError(
        status.HTTP_409_CONFLICT,
        ErrorCode.TOOL_NAME_TAKEN,
        "a tool with that name already exists",
    )

    async with client_raising(api, error) as http:
        response = await http.get("/boom")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "a tool with that name already exists",
        "code": "tool_name_taken",
    }


async def test_the_sentence_stays_where_clients_already_read_it(api: ModuleType) -> None:
    """``detail`` remains a string. The code is a sibling field, not a replacement.

    The whole point of the envelope: every client written against Phase 1 to 3 reads
    ``detail`` and keeps working, while the interface gains something stable to translate.
    Turning ``detail`` into an object would have been the tidier design and would have broken
    all of them at once.
    """
    error = ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.AGENT_NOT_FOUND, "agent not found")

    async with client_raising(api, error) as http:
        body = (await http.get("/boom")).json()

    assert isinstance(body["detail"], str)


async def test_an_http_exception_still_answers_as_it_always_did(api: ModuleType) -> None:
    """Not every refusal is ours. FastAPI raises its own for an unknown path or a bad method,
    and those must keep their shape — the web falls back to ``detail`` when no code arrives."""
    async with client_raising(
        api, HTTPException(status.HTTP_418_IM_A_TEAPOT, "short and stout")
    ) as http:
        response = await http.get("/boom")

    assert response.status_code == 418
    assert response.json() == {"detail": "short and stout"}


def test_every_code_is_spelled_the_way_the_web_expects() -> None:
    """Lowercase snake_case, because these are dictionary keys on the other side.

    A cheap test for a failure that is not cheap: a code with a capital or a hyphen still
    serialises, still reaches the browser, and simply never matches its entry — so the screen
    shows the English sentence and nothing anywhere reports a fault.
    """
    for code in ErrorCode:
        assert re.fullmatch(r"[a-z][a-z0-9_]*", code.value), code


def test_no_two_codes_share_a_value() -> None:
    """``StrEnum`` aliases a duplicate value onto the first member instead of complaining,
    which would leave two conditions translating to one sentence."""
    values = [code.value for code in ErrorCode]
    assert len(values) == len(set(values))
    assert len(values) == len(ErrorCode.__members__)
