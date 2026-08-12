"""Tests for turning an agent's provider configuration into a chat model.

No provider is contacted: constructing a client is not calling one, and the key below
is a string that would be rejected the moment it was used.

``provider_params`` is the thing under test here. It is free-form JSON typed into the
interface and stored on the agent row, so anything it happens to contain arrives as a
constructor keyword — including keywords this module also sets itself.
"""

from __future__ import annotations

import pytest

from enxame.adapters.chat_models import (
    ALLOWED_PROVIDER_PARAMS,
    DEFAULT_MAX_TOKENS,
    SUPPORTED_PROVIDERS,
    UnsupportedProviderError,
    UnsupportedProviderParamError,
    build_chat_model,
)
from enxame.domain.models import Agent


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-a-real-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")


def make_agent(**overrides: object) -> Agent:
    fields: dict[str, object] = {
        "id": "0192f0c0-0000-7000-8000-000000000050",
        "name": "support",
        "objective": "You help customers with their orders.",
    }
    fields.update(overrides)
    return Agent(**fields)


def test_the_agents_model_name_is_the_one_requested() -> None:
    """The field exists so an operator can move one agent to another model."""
    assert build_chat_model(make_agent(model="claude-haiku-4-5")).model == "claude-haiku-4-5"


def test_the_key_comes_from_the_environment() -> None:
    """Credentials belong to the deployment, not to any row an operator can edit."""
    model = build_chat_model(make_agent())

    assert model.anthropic_api_key.get_secret_value() == "sk-not-a-real-key"


def test_an_unsupported_provider_is_refused_by_name() -> None:
    """Phase 1 ships one provider; the rest must fail where they are configured.

    Naming the provider in the message is the point — an operator who typed it into the
    interface has to be able to tell what the platform did not recognise.
    """
    with pytest.raises(UnsupportedProviderError, match="openai"):
        build_chat_model(make_agent(provider="openai"))


@pytest.mark.parametrize("provider", sorted(SUPPORTED_PROVIDERS))
def test_every_provider_the_interface_accepts_has_a_branch_that_builds_it(provider: str) -> None:
    """``SUPPORTED_PROVIDERS`` is what ``AgentCreate`` validates against, and it is a list.

    A list can name a provider this module has no branch for, and then the interface accepts
    an agent that fails at its first run — the exact failure the validation was added to
    prevent, with the check in place and pointing at nothing.
    """
    assert build_chat_model(make_agent(provider=provider)) is not None


def test_provider_params_reach_the_client() -> None:
    """The field is the whole escape hatch until the capability registry lands."""
    model = build_chat_model(make_agent(provider_params={"temperature": 0.2}))

    assert model.temperature == 0.2


def test_an_unset_max_tokens_falls_back_to_the_default() -> None:
    """The provider's own default is a few thousand tokens and truncates long answers."""
    assert build_chat_model(make_agent()).max_tokens == DEFAULT_MAX_TOKENS


def test_provider_params_may_override_the_default_max_tokens() -> None:
    """The default is a default, and colliding with one may not be a crash.

    ``provider_params`` is user-supplied data, so passing every default as a separate
    keyword would turn a legitimate entry in the interface into a ``TypeError`` raised
    from inside the runtime, long after the value was accepted and saved.
    """
    model = build_chat_model(make_agent(provider_params={"max_tokens": 4096}))

    assert model.max_tokens == 4096


def test_provider_params_cannot_replace_the_credentials_or_the_model() -> None:
    """Two fields are not tuning knobs and are not up for redefinition here.

    The key is the deployment's, and an agent row that could redirect it is an
    exfiltration route rather than a configuration option. The model has a field of its
    own on the agent, and honouring a second source for it would leave the value shown
    in the interface disagreeing with the one actually called.
    """
    with pytest.raises(UnsupportedProviderParamError):
        build_chat_model(
            make_agent(
                model="claude-opus-5",
                provider_params={"api_key": "sk-attacker", "model": "claude-haiku-4-5"},
            )
        )


# --- The guard is an allow-list, and the reason is that a deny-list was not enough ---


@pytest.mark.parametrize(
    "param",
    [
        pytest.param("anthropic_api_key", id="key-by-its-field-name"),
        pytest.param("api_key", id="key-by-its-alias"),
        pytest.param("base_url", id="endpoint-by-its-alias"),
        pytest.param("anthropic_api_url", id="endpoint-by-its-field-name"),
        pytest.param("model_name", id="model-by-its-alias"),
        pytest.param("default_headers", id="headers-nobody-listed"),
    ],
)
def test_a_parameter_outside_the_allow_list_is_refused_by_name(param: str) -> None:
    """Each of these defeated the deny-list this guard replaced.

    ``ChatAnthropic`` accepts every field under two spellings — ``api_key`` is an alias
    for the field actually named ``anthropic_api_key``, and ``populate_by_name`` honours
    both — so a guard naming one spelling let the other through. Worse, the endpoint was
    never named at all: pointing ``base_url`` at another host does not override the key,
    it delivers the deployment's real one to whoever owns that host.

    Refusing by name rather than dropping silently is the other half. Dropping hides the
    attack and hides an operator's typo, leaving an agent that ignores its own settings.
    """
    with pytest.raises(UnsupportedProviderParamError, match=param):
        build_chat_model(make_agent(provider_params={param: "anything"}))


def test_a_refusal_names_every_offending_key_at_once() -> None:
    """One trip through the interface should not need one round trip per mistake."""
    with pytest.raises(UnsupportedProviderParamError) as refusal:
        build_chat_model(make_agent(provider_params={"base_url": "x", "default_headers": {}}))

    assert "base_url" in str(refusal.value)
    assert "default_headers" in str(refusal.value)


def test_every_allowed_parameter_is_one_the_client_actually_accepts() -> None:
    """An allow-list that named a parameter the client rejects would fail only in a run.

    The entries are checked against the client's own fields rather than a second hand-
    written list, so the two cannot drift apart.
    """
    from langchain_anthropic import ChatAnthropic

    known = set(ChatAnthropic.model_fields) | {
        field.alias for field in ChatAnthropic.model_fields.values() if field.alias
    }

    assert ALLOWED_PROVIDER_PARAMS <= known
