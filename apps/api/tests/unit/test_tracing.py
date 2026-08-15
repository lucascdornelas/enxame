"""When Langfuse is built, and — more importantly — when it is not.

The rule this file pins is the one that costs something if it is wrong: a deployment that
configured no tracing must not open a socket, and one that set the keys but not the host must
not fall back to Langfuse's cloud. CA1 says nothing leaves the operator's machine unless they
choose it, and a client library defaulting to its own SaaS is exactly the way that promise
gets broken by omission.
"""

from __future__ import annotations

import pytest

from enxame.adapters.tracing import build_callbacks, tracing_is_configured
from enxame.config import Settings, get_settings


def settings(**overrides: object) -> Settings:
    get_settings.cache_clear()
    return Settings(
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/enxame",
        redis_url="redis://127.0.0.1:1/0",
        **overrides,  # type: ignore[arg-type]
    )


def test_a_deployment_that_configured_nothing_traces_nothing() -> None:
    """The common case, and it has to cost nothing: no handler, no exporter, no socket."""
    assert tracing_is_configured(settings()) is False
    assert build_callbacks(settings()) == []


@pytest.mark.parametrize(
    "configured",
    [
        {"langfuse_public_key": "pk", "langfuse_secret_key": "sk"},
        {"langfuse_public_key": "pk", "langfuse_host": "http://langfuse:3000"},
        {"langfuse_secret_key": "sk", "langfuse_host": "http://langfuse:3000"},
    ],
)
def test_two_of_the_three_is_not_configured(configured: dict[str, str]) -> None:
    """Keys with no host would reach Langfuse's cloud, and a host with no keys is refused by
    it. Neither half is a deployment that has chosen tracing."""
    assert tracing_is_configured(settings(**configured)) is False


def test_the_host_has_no_default() -> None:
    """The line that keeps CA1. Langfuse's own client falls back to its cloud, so a default
    here would make forgetting one variable the difference between local telemetry and every
    prompt this platform runs being posted to a third party."""
    assert settings().langfuse_host is None


def test_all_three_together_builds_a_handler() -> None:
    built = build_callbacks(
        settings(
            langfuse_public_key="pk-lf-test",
            langfuse_secret_key="sk-lf-test",
            langfuse_host="http://langfuse:3000",
        )
    )

    assert len(built) == 1
    # By behaviour rather than by class name: `langfuse.langchain.CallbackHandler` is an
    # alias whose underlying class is named something else, and pinning that name would tie
    # this test to the library's internals rather than to what the runtime needs — an object
    # LangGraph will accept in `config["callbacks"]`.
    assert hasattr(built[0], "on_llm_start")
