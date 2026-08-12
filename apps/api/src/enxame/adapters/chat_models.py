"""Construction of a provider's chat model from an agent's configuration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from enxame.config import get_settings
from enxame.domain.models import Agent

if TYPE_CHECKING:
    # Only ever a return annotation, and annotations are strings in this module. Behind the
    # guard because ``api.schemas`` imports the two constants below to validate an agent at
    # creation, and a plain import would load the whole of ``langchain_core`` into the web
    # process to do it — a process that never builds a chat model.
    from langchain_core.language_models import BaseChatModel

# Providers cap their own output at a few thousand tokens, which truncates an answer
# that summarises several tool results. Set here as a default rather than a constant so
# an agent that needs another value can say so.
DEFAULT_MAX_TOKENS = 16_000

ANTHROPIC = "anthropic"

# The providers ``build_chat_model`` has a branch for, named so that a caller can ask
# *before* a run starts — ``AgentCreate`` refuses anything outside this set, which is the
# difference between an operator being told at the form and a run failing minutes later.
# Spelled from the same constant the branch below is written against so the two cannot
# disagree, and a test builds every name in it to prove the branch exists.
SUPPORTED_PROVIDERS = frozenset({ANTHROPIC})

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
    not be overridden would not be a default.

    ``AgentCreate`` now applies the same two rules at creation, reading these very names,
    so an operator hears about a rejected parameter at the form rather than from a run
    that failed. This check stays regardless: the executor loads an agent straight from
    the database, so every row written before that validator existed — and every row a
    future writer creates without going through the API — still arrives here. The
    per-provider capability registry that turns this into a lookup arrives in Phase 4.
    """
    settings = get_settings()

    if agent.provider == ANTHROPIC:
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
