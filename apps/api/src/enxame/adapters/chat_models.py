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

# An allow-list, and deliberately not a list of names to reject. The first version of
# this guard named the two parameters that looked dangerous — ``model`` and ``api_key``
# — and let four bypasses through, because the client accepts each of its fields under
# two spellings (``api_key`` is an alias for the field named ``anthropic_api_key``, and
# ``populate_by_name`` honours both) and because the endpoint itself, ``base_url``, was
# never on the list at all. Pointing that at another host does not override the key; it
# delivers the deployment's real one to whoever owns the host.
#
# A deny-list has to enumerate every parameter that could ever be dangerous, in a client
# whose fields change between releases. This list enumerates the ones that are known to
# be safe: sampling and budget knobs, nothing that decides who is called or with whose
# credentials. Anything not named here is refused, so a parameter added upstream is
# inert until someone decides it belongs.
ALLOWED_PROVIDER_PARAMS = frozenset(
    {
        "max_tokens",
        "temperature",
        "top_p",
        "top_k",
        "stop_sequences",
        "thinking",
        "max_retries",
        "default_request_timeout",
    }
)


class UnsupportedProviderError(Exception):
    """The agent names a provider this version cannot build."""


class UnsupportedProviderParamError(Exception):
    """``provider_params`` carries a key this version will not pass to the client."""


def build_chat_model(agent: Agent) -> BaseChatModel:
    """Build the agent's chat model.

    ``provider_params`` is free-form JSON typed into the interface, so whatever it holds
    would otherwise arrive as a constructor keyword. Only the tuning parameters in
    ``ALLOWED_PROVIDER_PARAMS`` are passed on; the rest is refused by name rather than
    dropped, so a typo shows up as an error an operator can read instead of an agent that
    quietly ignores its own settings.

    Within that set the user's value wins over the default, because a default that could
    not be overridden would not be a default. The per-provider capability registry and
    the validation at the interface arrive in Phase 4; until then this is the only place
    the field is checked.
    """
    settings = get_settings()

    if agent.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        rejected = sorted(set(agent.provider_params) - ALLOWED_PROVIDER_PARAMS)
        if rejected:
            raise UnsupportedProviderParamError(
                "provider_params not accepted for anthropic: " + ", ".join(rejected)
            )

        params: dict[str, Any] = {"max_tokens": DEFAULT_MAX_TOKENS, **agent.provider_params}

        return ChatAnthropic(
            model=agent.model,
            api_key=settings.anthropic_api_key.get_secret_value(),
            **params,
        )

    raise UnsupportedProviderError(f"provider not supported in this version: {agent.provider}")
