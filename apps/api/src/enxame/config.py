import os
from functools import lru_cache
from typing import Annotated

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

TOOL_SECRET_PREFIX = "TOOL_SECRET_"

# The web interface as it runs on the operator's own machine. A default rather than a
# mandatory setting because a first `docker compose up` has to work, and a *narrow*
# default rather than the wildcard the draft carried: Phase 1 ships no authentication, so
# the only thing standing between a hostile page and this API is the browser's refusal to
# send it a cross-origin JSON POST. A wildcard withdraws that refusal and lets any page
# the operator visits register tools, read every registered tool's configuration back out
# of the response, and start runs. Both spellings of localhost are listed because they are
# distinct origins to a browser and the same machine to everyone else.
DEFAULT_CORS_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Both optional, and neither is a mistake. A deployment that only ever calls Gemini has
    # no Anthropic key to give, and requiring one taught operators to write
    # ``ANTHROPIC_API_KEY=x`` — a placeholder that satisfies the setting and then fails from
    # inside the client on the first run. What replaces the boot-time guarantee is narrower
    # and more useful: ``adapters.chat_models`` refuses a provider whose key is absent and
    # names the variable to set, ``AgentCreate`` applies the same rule at the form, and
    # ``create_app`` says so once at startup when *no* provider is usable. The alternative,
    # refusing to boot, is rejected in ``api.main``.
    anthropic_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    # Embeddings only — no agent runs on OpenAI in this version. Optional like the two
    # above: a deployment that never registers an OpenAI-backed knowledge base needs no
    # such key, and the local embedder needs none at all.
    openai_api_key: SecretStr | None = None
    database_url: str
    redis_url: str

    # ``NoDecode`` because pydantic-settings would otherwise read a list-typed setting as
    # JSON and reject `CORS_ORIGINS=https://enxame.example` outright — an env file is a
    # place for plain values, so the splitting is done below instead.
    cors_origins: Annotated[list[str], NoDecode] = DEFAULT_CORS_ORIGINS

    # What the interface offers first. Read by ``GET /providers``, which is how the agent
    # form learns what to preselect; the same two values are repeated as literal defaults on
    # ``AgentCreate`` and ``domain.models.Agent`` for a body that omits them, and a test
    # pins the three together so a change here cannot leave the other two behind.
    default_provider: str = "google"
    # Was ``gemini-2.5-pro`` until Phase 3. Google no longer serves that model to new users
    # and it answered ``404 NOT_FOUND`` in a live run (`docs/2026-08-13-melhorias-propostas.md`),
    # while this deployment's own `.env` had quietly moved on — so the shipped default was a
    # value nobody used and nothing served. It is now a model in the provider's catalogue,
    # which a test enforces.
    default_model: str = "gemini-3.5-flash"
    max_iterations: int = 15
    run_soft_time_limit: int = 600

    # What a new knowledge base starts on. Local and keyless by default, so a deployment
    # that configured no credentials can still build one and search it.
    default_embedding_provider: str = "fastembed"
    default_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # How many links a chain of ``agent_completion`` triggers may have before it stops.
    #
    # In this phase it is the *only* barrier against a cycle running for ever: the spec
    # treats the agent's monthly cost ceiling (§5.5) as the final one, and that is Phase 4.
    # Registration warns about a cycle rather than refusing it — reprocessing until a
    # validation passes is a legitimate loop — so nothing else stands between a mistaken
    # trigger and an unbounded bill. It is deliberately small.
    max_chain_depth: int = 5

    # The ceiling on a webhook body, applied while the bytes are arriving rather than after
    # buffering them. The body ends up in the run's input and therefore in the model's
    # context, which is paid for per token — and ``/hooks/{token}`` is reachable without a
    # user session, so an unbounded one is an attack on the context window and on the bill
    # at the same time. Same number as ``tool_max_response_bytes``, which is the precedent
    # this deployment already set for "how much text is a caller allowed to hand us".
    webhook_max_body_bytes: int = 1_048_576

    tool_timeout: int = 30
    tool_max_response_bytes: int = 1_048_576
    tool_allow_private_ips: bool = False

    # The evaluation ceiling of §7.3.3, and it is softer than the number suggests: it frees
    # the coroutine awaiting the expression, not the thread evaluating it, because
    # synchronous Python cannot be interrupted. See ``adapters.transform_tool``.
    transform_timeout_seconds: float = 1.0
    # The ceiling the design does *not* name, and the one that actually bounds the work. An
    # expression is expensive because the collection it filters is large, so refusing a
    # large collection before evaluation prevents what the timeout can only report. Same
    # number as the default output ceiling: what a transform is allowed to read and what it
    # is allowed to return are the same order of magnitude.
    transform_max_input_bytes: int = 262_144

    log_level: str = "INFO"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        """Read ``a, b`` from the environment as two origins.

        An empty result is left empty rather than falling back to the default: an
        operator who sets ``CORS_ORIGINS=`` is asking for no cross-origin access at all,
        and quietly reinstating localhost would be the one answer they did not ask for.
        """
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    def tool_secret(self, env_name: str) -> str:
        """Reads a tool secret.

        The mandatory prefix is the security boundary: without it, a registered
        tool could reference ANTHROPIC_API_KEY and exfiltrate it.
        """
        if not env_name.startswith(TOOL_SECRET_PREFIX):
            raise ValueError(f"tool secret must use the {TOOL_SECRET_PREFIX} prefix: {env_name}")
        value = os.environ.get(env_name)
        if not value:
            raise ValueError(f"missing or empty environment variable: {env_name}")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
