"""Tests for turning an agent's provider configuration into a chat model.

No provider is contacted: constructing a client is not calling one, and the keys below are
strings that would be rejected the moment they were used.

``provider_params`` is the thing under test here. It is free-form JSON typed into the
interface and stored on the agent row, so anything it happens to contain arrives as a
constructor keyword — including keywords this module also sets itself.

Everything is parametrised over the registry rather than written once per provider. A test
that names ``anthropic`` is a test a second provider does not have; the whole point of the
registry is that the guarantees are the same for every entry, and the way to keep that true
is for the suite to enumerate the entries itself.
"""

from __future__ import annotations

from typing import Any

import pytest

from enxame.adapters.chat_models import (
    ANTHROPIC,
    DEFAULT_MAX_TOKENS,
    GOOGLE,
    PROVIDERS,
    SUPPORTED_PROVIDERS,
    ProviderNotConfiguredError,
    UnsupportedProviderError,
    UnsupportedProviderParamError,
    allowed_params_for,
    build_chat_model,
    configured_providers,
)
from enxame.config import get_settings
from enxame.domain.models import Agent

EVERY_PROVIDER = sorted(SUPPORTED_PROVIDERS)

# A model name per provider, so a test can move an agent onto a second model and assert the
# name arrived. Not a name either client validates — neither checks its ``model`` against a
# catalogue — but a plausible one, because a reader should not have to wonder whether the
# string is load-bearing.
OTHER_MODEL = {ANTHROPIC: "claude-haiku-4-5", GOOGLE: "gemini-2.5-flash"}


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-a-real-key")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-not-a-real-key")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    get_settings.cache_clear()


def make_agent(**overrides: object) -> Agent:
    fields: dict[str, object] = {
        "id": "0192f0c0-0000-7000-8000-000000000050",
        "name": "support",
        "objective": "You help customers with their orders.",
    }
    fields.update(overrides)
    return Agent(**fields)


def for_provider(provider: str, **overrides: object) -> Agent:
    """An agent on ``provider``, on that provider's own default model."""
    return make_agent(provider=provider, model=PROVIDERS[provider].default_model, **overrides)


def key_on(model: Any, provider: str) -> str:
    """The key the built client is holding, read through the field the registry configures."""
    return getattr(model, PROVIDERS[provider].key_setting).get_secret_value()


def client_accepts(model: Any) -> set[str]:
    """Every keyword the built client would take: its field names and their aliases.

    Taken from the object the registry's own builder returned rather than from a second,
    hand-written mapping of provider to class — which would be one more thing to update when
    a provider is added, and the one thing whose staleness this file exists to catch.
    """
    fields = type(model).model_fields
    return set(fields) | {spec.alias for spec in fields.values() if spec.alias}


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_the_agents_model_name_is_the_one_requested(provider: str) -> None:
    """The field exists so an operator can move one agent to another model."""
    wanted = OTHER_MODEL[provider]

    assert build_chat_model(make_agent(provider=provider, model=wanted)).model == wanted


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_the_key_comes_from_the_environment(provider: str) -> None:
    """Credentials belong to the deployment, not to any row an operator can edit."""
    model = build_chat_model(for_provider(provider))

    assert (
        key_on(model, provider)
        == {
            ANTHROPIC: "sk-not-a-real-key",
            GOOGLE: "goog-not-a-real-key",
        }[provider]
    )


def test_each_provider_is_given_its_own_key_and_not_another_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The registry says which setting holds which key, and getting it wrong is silent.

    A single ``settings.anthropic_api_key`` left behind in a copied branch builds a Gemini
    client holding an Anthropic key: it constructs, it is stored, and the first run of that
    agent posts the deployment's Anthropic credential to Google.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-anthropic-only")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-google-only")
    get_settings.cache_clear()

    assert key_on(build_chat_model(for_provider(ANTHROPIC)), ANTHROPIC) == "sk-anthropic-only"
    assert key_on(build_chat_model(for_provider(GOOGLE)), GOOGLE) == "goog-google-only"


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_provider_offers_the_model_it_defaults_to(provider: str) -> None:
    """The catalogue must contain the value the form starts on.

    Otherwise the agent form opens on a model its own validation refuses — the exact shape
    of failure this catalogue exists to remove, reproduced one layer up.
    """
    spec = PROVIDERS[provider]

    assert spec.default_model in spec.models


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_provider_offers_the_cheap_model_the_summariser_will_ask_for(provider: str) -> None:
    """Memory summarisation runs on ``cheap_model`` (§5.3), so it has to be a real model.

    Pinned per provider rather than fixed at ``claude-haiku-4-5`` as the design writes it:
    a deployment holding only a Google key would otherwise have no memory at all, because
    the one model named for the job belongs to a provider it cannot call.
    """
    spec = PROVIDERS[provider]

    assert spec.cheap_model in spec.models


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_no_provider_offers_a_model_belonging_to_another(provider: str) -> None:
    """The failure this whole task exists to stop, asserted at the registry.

    ``provider: anthropic, model: gemini-2.5-pro`` was accepted with a 201 and discovered as
    a ``404 NOT_FOUND`` inside a worker minutes later — twice, across two live verifications.
    """
    others = {
        model for name, spec in PROVIDERS.items() if name != provider for model in spec.models
    }

    assert PROVIDERS[provider].models.isdisjoint(others)


def test_an_unsupported_provider_is_refused_by_name() -> None:
    """The registry has no entry, and the refusal must say which name it did not find.

    Naming the provider in the message is the point — an operator who typed it into the
    interface has to be able to tell what the platform did not recognise.
    """
    with pytest.raises(UnsupportedProviderError, match="openai"):
        build_chat_model(make_agent(provider="openai"))


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_every_provider_the_interface_accepts_has_an_entry_that_builds_it(provider: str) -> None:
    """``SUPPORTED_PROVIDERS`` is what ``AgentCreate`` validates against, and it is a list.

    A list can name a provider whose registry entry does not build — a builder importing a
    package that is not installed, a key setting spelled wrong — and then the interface
    accepts an agent that fails at its first run: the exact failure the validation was added
    to prevent, with the check in place and pointing at nothing.
    """
    assert build_chat_model(for_provider(provider)) is not None


# --- A provider this deployment has no key for ---


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_provider_with_no_key_is_refused_by_name_and_names_the_variable(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both keys are optional now, so "not configured" is an ordinary state, not a bug.

    The message has two jobs and a test for each half: an operator has to learn which
    provider was refused, and — because they cannot fix this from the interface at all —
    which line to add to ``.env``. A refusal that says only "not configured" sends them to
    read the source.
    """
    monkeypatch.delenv(PROVIDERS[provider].key_env_var)
    get_settings.cache_clear()

    with pytest.raises(ProviderNotConfiguredError) as refusal:
        build_chat_model(for_provider(provider))

    assert provider in str(refusal.value)
    assert PROVIDERS[provider].key_env_var in str(refusal.value)


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_key_set_to_nothing_counts_as_no_key(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``.env.example`` ships every credential as ``NAME=``, so this is the ordinary case.

    A deployment that only uses Gemini still has an empty ``ANTHROPIC_API_KEY=`` line from
    the template. Read as "present", it advertises Anthropic in the interface and hands the
    client an empty string — turning a blank in a config file into a 401 from a provider,
    reported on a run, minutes later.
    """
    monkeypatch.setenv(PROVIDERS[provider].key_env_var, "   ")
    get_settings.cache_clear()

    with pytest.raises(ProviderNotConfiguredError):
        build_chat_model(for_provider(provider))


def test_configured_providers_is_the_deployments_answer_not_the_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two different questions, and an agent needs both to be yes.

    ``SUPPORTED_PROVIDERS`` says the code can build it. This says the deployment can pay for
    it. Collapsing them into one set is what would make ``GET /providers`` offer a choice
    that ``AgentCreate`` then refuses.
    """
    assert configured_providers() == SUPPORTED_PROVIDERS

    monkeypatch.delenv("ANTHROPIC_API_KEY")
    get_settings.cache_clear()
    assert configured_providers() == frozenset({GOOGLE})

    monkeypatch.delenv("GOOGLE_API_KEY")
    get_settings.cache_clear()
    assert configured_providers() == frozenset()


# --- The tuning parameters, and the fact that the vocabularies differ ---


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_provider_params_reach_the_client(provider: str) -> None:
    """The field is the whole escape hatch; ``temperature`` is the one name both share."""
    model = build_chat_model(for_provider(provider, provider_params={"temperature": 0.2}))

    assert model.temperature == 0.2


def test_an_unset_max_tokens_falls_back_to_the_default_for_anthropic() -> None:
    """``ChatAnthropic`` leaves ``max_tokens`` unset and the API's ceiling truncates."""
    assert build_chat_model(for_provider(ANTHROPIC)).max_tokens == DEFAULT_MAX_TOKENS


def test_google_is_given_no_output_budget_at_all() -> None:
    """The Anthropic default is deliberately not mirrored, and this is where that is pinned.

    Unset means the model's own maximum for Gemini rather than a low fallback, and 2.5 Pro
    thinks by default with the thinking tokens charged against the same budget. Copying
    16,000 across would lower the working ceiling *and* spend part of it on reasoning the
    operator never sees — truncating the long tool-result summaries the Anthropic default
    exists to protect.
    """
    assert build_chat_model(for_provider(GOOGLE)).max_output_tokens is None


def test_provider_params_may_override_the_default_max_tokens() -> None:
    """The default is a default, and colliding with one may not be a crash.

    ``provider_params`` is user-supplied data, so passing every default as a separate
    keyword would turn a legitimate entry in the interface into a ``TypeError`` raised
    from inside the runtime, long after the value was accepted and saved.
    """
    model = build_chat_model(for_provider(ANTHROPIC, provider_params={"max_tokens": 4096}))

    assert model.max_tokens == 4096


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_provider_params_cannot_replace_the_credentials_or_the_model(provider: str) -> None:
    """Two fields are not tuning knobs and are not up for redefinition here.

    The key is the deployment's, and an agent row that could redirect it is an
    exfiltration route rather than a configuration option. The model has a field of its
    own on the agent, and honouring a second source for it would leave the value shown
    in the interface disagreeing with the one actually called.
    """
    with pytest.raises(UnsupportedProviderParamError):
        build_chat_model(
            for_provider(
                provider,
                provider_params={"api_key": "stolen", "model": OTHER_MODEL[provider]},
            )
        )


@pytest.mark.parametrize(
    ("provider", "param"),
    [
        # --- Anthropic. Each of these defeated the deny-list this guard replaced. ---
        pytest.param(ANTHROPIC, "anthropic_api_key", id="anthropic-key-by-its-field-name"),
        pytest.param(ANTHROPIC, "api_key", id="anthropic-key-by-its-alias"),
        pytest.param(ANTHROPIC, "base_url", id="anthropic-endpoint-by-its-alias"),
        pytest.param(ANTHROPIC, "anthropic_api_url", id="anthropic-endpoint-by-its-field-name"),
        pytest.param(ANTHROPIC, "model_name", id="anthropic-model-by-its-alias"),
        pytest.param(ANTHROPIC, "default_headers", id="anthropic-headers-nobody-listed"),
        # --- Google, whose credential surface is larger rather than equivalent. ---
        pytest.param(GOOGLE, "google_api_key", id="google-key-by-its-field-name"),
        pytest.param(GOOGLE, "api_key", id="google-key-by-its-alias"),
        pytest.param(GOOGLE, "base_url", id="google-endpoint-by-its-field-name"),
        pytest.param(GOOGLE, "client_options", id="google-endpoint-by-its-alias"),
        pytest.param(GOOGLE, "credentials", id="google-a-second-credential-type"),
        pytest.param(GOOGLE, "client_args", id="google-transport-arguments"),
        pytest.param(GOOGLE, "client", id="google-a-preassembled-client"),
        pytest.param(GOOGLE, "project", id="google-whose-account-is-billed"),
        pytest.param(GOOGLE, "vertexai", id="google-a-different-api-and-credential-source"),
        pytest.param(GOOGLE, "additional_headers", id="google-headers-nobody-listed"),
        pytest.param(GOOGLE, "model_kwargs", id="google-the-passthrough-that-defeats-a-list"),
    ],
)
def test_a_parameter_outside_the_allow_list_is_refused_by_name(provider: str, param: str) -> None:
    """The guard is an allow-list because a deny-list was not enough, twice over.

    Both clients accept every field under two spellings — ``populate_by_name`` is on for
    both — so a guard naming one spelling lets the other through: ``api_key`` is an alias
    for ``anthropic_api_key`` and, separately, for ``google_api_key``, and Google spells
    ``base_url`` as ``client_options`` too. Worse, the endpoint was never named at all in
    the first version: pointing it at another host does not override the key, it delivers
    the deployment's real one to whoever owns that host.

    Google then adds surface Anthropic has no equivalent of. ``credentials`` is a second
    kind of credential entirely, ``client`` is a fully assembled client this module never
    saw, ``client_args`` reaches the transport, ``project`` says whose account is billed,
    and ``vertexai`` moves the call onto a different API with a different credential source.
    ``model_kwargs`` is the one that would defeat any list, allow or deny: it is a dict
    forwarded verbatim to the generation call.

    Refusing by name rather than dropping silently is the other half. Dropping hides the
    attack and hides an operator's typo, leaving an agent that ignores its own settings.
    """
    with pytest.raises(UnsupportedProviderParamError, match=param):
        build_chat_model(for_provider(provider, provider_params={param: "anything"}))


@pytest.mark.parametrize(
    ("provider", "param"),
    [
        pytest.param(GOOGLE, "max_tokens", id="google-output-budget-by-its-alias"),
        pytest.param(GOOGLE, "stop_sequences", id="google-stop-by-its-alias"),
        pytest.param(GOOGLE, "request_timeout", id="google-timeout-by-its-alias"),
        pytest.param(ANTHROPIC, "max_tokens_to_sample", id="anthropic-budget-by-its-alias"),
        pytest.param(ANTHROPIC, "stop", id="anthropic-stop-by-its-alias"),
        pytest.param(ANTHROPIC, "timeout", id="anthropic-timeout-by-its-alias"),
    ],
)
def test_a_harmless_knob_spelled_as_its_alias_is_refused_too(provider: str, param: str) -> None:
    """Each list names canonical field names only, and this is what that costs and buys.

    These are not dangerous parameters — they are the same sampling knobs the lists already
    allow, under the clients' other spellings — and they are refused anyway. Admitting them
    would put one setting behind two keys of the same JSON object, where the alias silently
    wins over the canonical name and over the defaults ``build_chat_model`` merges in:
    ``{"max_output_tokens": 100, "max_tokens": 200}`` builds a Gemini client capped at 200,
    with nothing on the screen saying which of the two the operator's own value was.

    The overlap is why this is not obvious. ``max_tokens`` is Anthropic's *field name* and
    Google's *alias*; ``stop_sequences`` is Anthropic's field name and Google's alias. A
    shared allow-list would have accepted all six of these silently.
    """
    with pytest.raises(UnsupportedProviderParamError, match=param):
        build_chat_model(for_provider(provider, provider_params={param: 1}))


def test_a_parameter_one_provider_allows_is_not_thereby_allowed_on_the_other() -> None:
    """The reason the lists are per provider rather than one union of both.

    ``thinking`` is Anthropic's reasoning budget and has no spelling in Google's client at
    all; ``thinking_budget`` is Google's and has none in Anthropic's. A shared list would
    accept each on both, and the wrong half would fail as a pydantic error raised from
    inside a client during a run, rather than as a sentence at the form.
    """
    with pytest.raises(UnsupportedProviderParamError, match="thinking"):
        build_chat_model(for_provider(GOOGLE, provider_params={"thinking": {"type": "enabled"}}))

    with pytest.raises(UnsupportedProviderParamError, match="thinking_budget"):
        build_chat_model(for_provider(ANTHROPIC, provider_params={"thinking_budget": 1024}))


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_refusal_names_every_offending_key_at_once(provider: str) -> None:
    """One trip through the interface should not need one round trip per mistake."""
    with pytest.raises(UnsupportedProviderParamError) as refusal:
        build_chat_model(for_provider(provider, provider_params={"base_url": "x", "nonsense": 1}))

    assert "base_url" in str(refusal.value)
    assert "nonsense" in str(refusal.value)


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_refusal_names_the_provider_it_is_speaking_for(provider: str) -> None:
    """ "``max_output_tokens`` is not accepted" is a puzzle without it.

    With two providers whose vocabularies differ, the same parameter is legitimate on one
    and refused on the other, and a message that does not say which one it is answering for
    reads as the platform being broken.
    """
    with pytest.raises(UnsupportedProviderParamError, match=provider):
        build_chat_model(for_provider(provider, provider_params={"nonsense": 1}))


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_every_allowed_parameter_is_one_that_provider_s_client_accepts(provider: str) -> None:
    """An allow-list naming a parameter its client rejects would fail only inside a run.

    Per provider, because that is the failure this guards against most directly: a list
    copied from one client to the other keeps names the second one has never heard of, and
    the agent is accepted at the form and dies at the first call. The entries are checked
    against the client the registry actually built, so the two cannot drift.
    """
    accepted = client_accepts(build_chat_model(for_provider(provider)))

    assert allowed_params_for(provider) <= accepted


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_every_allowed_parameter_is_actually_settable(provider: str) -> None:
    """Being a field name is not the same as being accepted, and the suite checked only the first.

    A name can be in ``model_fields`` and still be rejected on construction — by a validator,
    or by a type the value cannot be. Passing every allowed parameter at once also proves the
    list has no member that collides with what the builder sets itself.
    """
    values: dict[str, Any] = {
        "max_tokens": 1024,
        "max_output_tokens": 1024,
        "temperature": 0.5,
        "top_p": 0.9,
        "top_k": 20,
        "stop": ["END"],
        "stop_sequences": ["END"],
        "thinking": {"type": "disabled"},
        "thinking_budget": 0,
        "max_retries": 1,
        "timeout": 30,
        "default_request_timeout": 30,
        "n": 1,
        "safety_settings": {},
        "response_mime_type": "text/plain",
    }
    params = {name: values[name] for name in allowed_params_for(provider)}

    assert build_chat_model(for_provider(provider, provider_params=params)) is not None
