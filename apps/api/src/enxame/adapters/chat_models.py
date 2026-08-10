"""Construction of a provider's chat model from an agent's configuration."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel

from enxame.config import get_settings
from enxame.domain.models import Agent

# Providers cap their own output at a few thousand tokens, which truncates an answer
# that summarises several tool results. Set here as a default rather than a constant so
# an agent that needs another value can say so.
DEFAULT_MAX_TOKENS = 16_000

# Set from the agent and the environment after ``provider_params`` has been applied, so
# no entry in that field can redirect either. The key belongs to the deployment — an
# agent row that could replace it is an exfiltration route, not a configuration option —
# and the model has a dedicated field whose value is what the interface displays.
RESERVED_PARAMS = ("model", "api_key")


class UnsupportedProviderError(Exception):
    """The agent names a provider this version cannot build."""


def build_chat_model(agent: Agent) -> BaseChatModel:
    """Build the agent's chat model.

    ``provider_params`` is passed through as constructor keywords. It is free-form JSON
    typed into the interface, so it is merged over the defaults rather than passed
    alongside them: two keyword arguments of the same name are a ``TypeError``, and one
    raised from here would turn a legitimate entry into a crash inside a run, long after
    the value was accepted and saved. The per-provider capability registry and the
    validation at the interface arrive in Phase 4.
    """
    settings = get_settings()

    if agent.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        params: dict[str, Any] = {"max_tokens": DEFAULT_MAX_TOKENS, **agent.provider_params}
        for reserved in RESERVED_PARAMS:
            params.pop(reserved, None)

        return ChatAnthropic(
            model=agent.model,
            api_key=settings.anthropic_api_key.get_secret_value(),
            **params,
        )

    raise UnsupportedProviderError(f"provider not supported in this version: {agent.provider}")
