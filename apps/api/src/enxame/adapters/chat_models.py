"""Construction of a provider's chat model from an agent's configuration.

One registry entry per provider, and everything that differs between them lives in it: the
setting that holds the key, the model to fall back to, the parameters an operator may pass,
and the builder. Adding a third provider is a new entry plus a dependency; nothing above this
module learns a provider's name from anywhere else.

The allow-lists are **per provider**, which is the point rather than a detail. The clients
share a vocabulary only in part — ``max_tokens`` is Anthropic's field name and Google's
*alias*, ``stop_sequences`` is Anthropic's field name and Google's alias — so one shared list
would silently accept, on each client, names belonging to the other. Each list names
canonical field names only, so a single setting can never arrive under two keys of the same
JSON object with the alias quietly winning over the canonical name.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from enxame.config import Settings, get_settings
from enxame.domain.models import Agent

if TYPE_CHECKING:
    # Only ever a return annotation, and annotations are strings in this module. Behind the
    # guard because ``api.schemas`` imports from here to validate an agent at creation, and a
    # plain import would load ``langchain_core`` into the web process to do it — a process
    # that never builds a chat model.
    from langchain_core.language_models import BaseChatModel

ANTHROPIC = "anthropic"
GOOGLE = "google"

# Anthropic's client leaves ``max_tokens`` unset and the API's own ceiling is a few thousand
# tokens, which truncates an answer summarising several tool results. A default rather than a
# constant, so an agent that needs another value can say so.
DEFAULT_MAX_TOKENS = 16_000


class UnsupportedProviderError(Exception):
    """The agent names a provider this version has no entry for."""


class UnsupportedProviderParamError(Exception):
    """``provider_params`` carries a key this provider will not be passed."""


class ProviderNotConfiguredError(Exception):
    """The provider is supported, but this deployment holds no key for it."""


def _build_anthropic(model: str, key: str, params: dict[str, Any]) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(model=model, api_key=key, **params)


def _build_google(model: str, key: str, params: dict[str, Any]) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=model, google_api_key=key, **params)


@dataclass(frozen=True)
class ProviderSpec:
    """Everything about a provider that the rest of the system must not have to know.

    ``key_setting`` is the attribute on ``Settings``, and it is also the field the built
    client holds its credential in — the two were named alike so one string serves both, and
    so a test can read back the key the client was actually handed.

    ``build`` imports its SDK inside the call. The web process answers ``/health`` and the
    tool routes without ever constructing a model, and a module-level import would put every
    provider's SDK in it — so a broken install of one would take down the endpoint that
    exists to report what is broken.
    """

    key_setting: str
    default_model: str
    allowed_params: frozenset[str]
    build: Callable[[str, str, dict[str, Any]], BaseChatModel]
    # What the builder sets when the operator did not. Merged *under* the operator's values,
    # because a default that could not be overridden would not be a default.
    defaults: Mapping[str, Any] = field(default_factory=dict)

    @property
    def key_env_var(self) -> str:
        """The name to put in `.env`, which is what a refusal has to be able to quote."""
        return self.key_setting.upper()


PROVIDERS: Mapping[str, ProviderSpec] = {
    ANTHROPIC: ProviderSpec(
        key_setting="anthropic_api_key",
        default_model="claude-opus-5",
        allowed_params=frozenset(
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
        ),
        build=_build_anthropic,
        defaults={"max_tokens": DEFAULT_MAX_TOKENS},
    ),
    GOOGLE: ProviderSpec(
        key_setting="google_api_key",
        default_model="gemini-2.5-pro",
        allowed_params=frozenset(
            {
                "max_output_tokens",
                "temperature",
                "top_p",
                "top_k",
                "stop",
                "thinking_budget",
                "max_retries",
                "timeout",
                "n",
                "safety_settings",
                "response_mime_type",
            }
        ),
        build=_build_google,
        # No output budget, and deliberately not a mirror of Anthropic's. Unset means the
        # model's own maximum for Gemini, while 2.5 Pro thinks by default and charges those
        # tokens against the same budget — so copying 16,000 across would lower the working
        # ceiling *and* spend part of it on reasoning the operator never sees.
        defaults={},
    ),
}

# What ``build_chat_model`` has an entry for, named so a caller can ask *before* a run
# starts: ``AgentCreate`` refuses anything outside this set, which is the difference between
# an operator being told at the form and a run failing minutes later.
SUPPORTED_PROVIDERS = frozenset(PROVIDERS)


def provider_spec(provider: str) -> ProviderSpec:
    """The registry entry, or a refusal naming what was not found."""
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise UnsupportedProviderError(f"provider not supported in this version: {provider}")
    return spec


def allowed_params_for(provider: str) -> frozenset[str]:
    """The tuning parameters this provider accepts from an agent's configuration."""
    return provider_spec(provider).allowed_params


def _configured_key(spec: ProviderSpec, settings: Settings) -> str | None:
    """The deployment's key for this provider, or ``None`` when there is nothing usable.

    Blank counts as absent. ``GOOGLE_API_KEY=`` left unfilled in a copied `.env` is a line
    somebody meant to complete, and treating it as configured offers the provider in the
    interface and then fails at the first call with whatever the SDK says about an empty
    credential — a message about the vendor's client, not about this deployment's setup.
    """
    secret = getattr(settings, spec.key_setting, None)
    if secret is None:
        return None
    return secret.get_secret_value().strip() or None


def configured_providers(settings: Settings | None = None) -> frozenset[str]:
    """Which providers this deployment can actually be asked to call.

    ``SUPPORTED_PROVIDERS`` says what the code can build; this says what the deployment holds
    a key for. The interface offers the second, so an operator is never shown a choice the
    agent form would go on to refuse.
    """
    resolved = settings or get_settings()
    return frozenset(
        name for name, spec in PROVIDERS.items() if _configured_key(spec, resolved) is not None
    )


def build_chat_model(agent: Agent) -> BaseChatModel:
    """Build the agent's chat model, refusing anything this deployment cannot honour.

    ``provider_params`` is free-form JSON typed into the interface, so whatever it holds
    would otherwise arrive as a constructor keyword. Only the names in this provider's
    ``allowed_params`` are passed on; the rest is refused **by name**, because dropping
    silently hides both an attack and an operator's typo, leaving an agent that quietly
    ignores its own settings.

    An allow-list rather than a list of names to reject, for a reason each client
    demonstrates. Every field answers to two spellings — ``api_key`` is an alias of
    ``anthropic_api_key`` and of ``google_api_key``, and ``populate_by_name`` honours both —
    and the endpoint, ``base_url``, is dangerous without looking it: pointing it at another
    host does not override the key, it delivers the deployment's real one to whoever owns
    that host. Google's client adds ``credentials``, ``client_options``, ``client_args``,
    ``client`` and ``project`` to the same surface, across 49 fields. A deny-list has to
    enumerate all of it, in clients whose fields change between releases; this list
    enumerates what is known to be safe, so a parameter added upstream is inert until
    somebody decides it belongs.
    """
    spec = provider_spec(agent.provider)
    key = _configured_key(spec, get_settings())
    if key is None:
        raise ProviderNotConfiguredError(
            f"provider '{agent.provider}' has no key in this deployment: set {spec.key_env_var}"
        )

    rejected = sorted(set(agent.provider_params) - spec.allowed_params)
    if rejected:
        raise UnsupportedProviderParamError(
            f"provider_params not accepted for {agent.provider}: " + ", ".join(rejected)
        )

    params: dict[str, Any] = {**spec.defaults, **agent.provider_params}
    return spec.build(agent.model, key, params)
