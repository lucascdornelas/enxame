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


# The models each provider can be asked for, and the cheap one to summarise with.
#
# **Why a catalogue at all.** ``provider: anthropic, model: gemini-2.5-pro`` used to be
# accepted with a 201 and discovered as a ``404 NOT_FOUND`` inside a worker minutes later.
# That class of error cost a real run in each of the first two live verifications, and no
# amount of care at the form prevents it while ``model`` is a free string.
#
# **Why static, and what that costs.** A fixed list refuses today the model a vendor shipped
# yesterday. The trade is deliberate (D4): the deployment is self-hosted, adding an entry is
# one line here, and `GET /providers` publishes the list so the form is a select rather than
# a text box — which removes the mistake at its source instead of catching it afterwards.
# The alternative, reading each vendor's models endpoint live, never goes stale and adds a
# network call plus a cache plus a failure mode to the form; it is where to go if this list
# starts hurting.
#
# **Sources, so the next reader can check rather than trust.** Anthropic:
# `platform.claude.com/docs/en/models/overview`, read 2026-09-19. Google:
# `ai.google.dev/gemini-api/docs/models` and its changelog, read 2026-09-19.
#
# **What a local proxy serves is not a source.** A development deployment may route these
# calls through an OAuth proxy that publishes its own names — a bare `gemini-3-flash` where
# the vendor ships `gemini-3-flash-preview`, or a `gemini-3.1-pro-low` where the vendor has
# no such model at all. That last one is the shape to watch for: `low`/`medium`/`high` is
# the `thinking_level` *parameter*, and a name carrying it is a parameter flattened into an
# id. This list names what the vendor serves, so an agent configured in development still
# resolves in production; map the proxy's spelling to these names at the proxy.
#
# Chat models only. Both vendors publish far more — embeddings, image, TTS, video, robotics,
# computer use — and none of them can serve an agent turn, so offering one would be offering
# a choice that fails on first use. Google's *preview* models are excluded for a softer
# reason: they are the entries most likely to be withdrawn, and this list is checked by hand.
ANTHROPIC_MODELS = frozenset(
    {
        "claude-fable-5-1",
        "claude-fable-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-opus-4-6",
        "claude-sonnet-5",
        "claude-sonnet-4-6",
        "claude-haiku-4-5",
    }
)

# ``gemini-2.5-pro`` is **deliberately absent** although Google still documents it as stable.
# `docs/2026-08-13-melhorias-propostas.md` records it answering ``404 NOT_FOUND`` for this
# deployment — Google no longer serves it to new users — and a catalogue that offers a model
# this project has watched fail is a catalogue doing the opposite of its job. Add it back if
# it starts working here; that is the one line the paragraph above promises.
GOOGLE_MODELS = frozenset(
    {
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    }
)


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
    # Every model this provider may be asked for. Published by ``GET /providers`` so the
    # agent form is a select, and enforced by ``AgentCreate`` so a direct API call cannot
    # store what the form would not offer.
    models: frozenset[str]
    # What summarises this provider's agents' memory: compression, not reasoning (§5.3).
    #
    # Per provider rather than the single ``claude-haiku-4-5`` the design names, because the
    # deployment may hold one key: pinning the summariser to Anthropic would mean an
    # all-Google deployment has no memory at all, and the feature would fail for a reason
    # nothing in the agent's configuration explains.
    cheap_model: str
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
        models=ANTHROPIC_MODELS,
        cheap_model="claude-haiku-4-5",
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
        # Was ``gemini-2.5-pro``, which this deployment's `.env` had already overridden and
        # which `docs/2026-08-13-melhorias-propostas.md` records answering 404. A default
        # nobody uses and nothing serves is a trap for the next deployment that copies
        # `.env.example` and changes nothing.
        default_model="gemini-3.5-flash",
        models=GOOGLE_MODELS,
        # Google's own documentation calls the Flash-Lite tier its fastest and most
        # cost-effective, which is the whole requirement for a summariser.
        cheap_model="gemini-3.5-flash-lite",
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


def build_summary_model(provider: str) -> tuple[str, BaseChatModel]:
    """This provider's cheap model, and the name it will be billed under (§5.3).

    The name is returned rather than left implicit because the caller has to price the call,
    and pricing it with the *agent's* model would report a Haiku call at Opus rates on every
    successful run.

    No ``provider_params``. They are the operator's settings for the agent's own reasoning —
    a thinking budget, a temperature — and none of them is a statement about compressing a
    transcript. The provider's ``defaults`` are still applied, because Anthropic's client
    requires ``max_tokens`` at all.
    """
    spec = provider_spec(provider)
    key = _configured_key(spec, get_settings())
    if key is None:
        raise ProviderNotConfiguredError(
            f"provider '{provider}' has no key in this deployment: set {spec.key_env_var}"
        )
    return spec.cheap_model, spec.build(spec.cheap_model, key, dict(spec.defaults))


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


def build_direct_chat_model(
    provider: str,
    model: str,
    settings: Settings | None = None,
    params: dict[str, Any] | None = None,
) -> BaseChatModel:
    """Build a chat model directly by provider and model name.

    Used by the Solution Architect and background reasoning tasks where no persisted
    Agent row exists.
    """
    resolved = settings or get_settings()
    spec = provider_spec(provider)
    key = _configured_key(spec, resolved)
    if key is None:
        raise ProviderNotConfiguredError(
            f"provider '{provider}' has no key in this deployment: set {spec.key_env_var}"
        )
    merged_params: dict[str, Any] = {**spec.defaults, **(params or {})}
    return spec.build(model, key, merged_params)


async def probe_model(provider: str, model: str) -> None:
    """Ask the vendor whether this key reaches this model. Returns on yes, raises on no.

    **Why this exists at all.** The catalogue above is hand-kept and static, which the comment
    on it defends — but there is a question it structurally cannot answer: what a *particular
    key* is entitled to. A model listed here, offered by the form and chosen by an operator can
    still be refused by the vendor, and it surfaces as a 404 inside a worker, minutes later, in
    the vendor's words. That fault has cost a live run in three phases running
    (`docs/2026-08-14-fase-3-verificacao.md`), and no amount of editing the list prevents it.

    **On demand, never in a listing.** This spends tokens. Probing twelve models on every load
    of the agent form would be slow and would be a bill; probing one, when somebody asks, is a
    few tokens against a mistake that costs a whole run.

    **The smallest request the client will make**, with the provider's own defaults so the
    parameters are the ones a real run would use. Nothing is read from the answer: what is
    being tested is whether an answer arrives.

    Raises whatever the vendor's client raises. The caller reports it rather than translating
    it — the vendor's own words are the difference between "wrong name" and "your key is not
    entitled to this one", and neither this module nor the route can tell those apart.
    """
    spec = provider_spec(provider)
    key = _configured_key(spec, get_settings())
    if key is None:
        raise ProviderNotConfiguredError(
            f"provider '{provider}' has no key in this deployment: set {spec.key_env_var}"
        )
    await spec.build(model, key, dict(spec.defaults)).ainvoke("ping")
