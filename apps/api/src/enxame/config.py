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

    # AES-256-GCM master key for encrypting secrets in the database (channels, tools).
    # 64 hex characters (32 bytes) or passphrase. If absent, an ephemeral development key is used with a warning.
    encryption_master_key: SecretStr | None = None

    # Authentication settings
    auth_disabled: bool = True
    auth_provider: str = "local"
    jwt_secret: SecretStr = SecretStr("enxame-dev-insecure-jwt-secret-key-32-chars-long")
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 60 * 24 * 7
    supabase_jwt_secret: SecretStr | None = None
    supabase_url: str | None = None
    supabase_anon_key: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None

    # Origins the browser is allowed to call this API from, comma separated.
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

    # Dedicated model configuration for the Solution Architect conversational engine (§ADR-0002).
    # When omitted, falls back to the deployment's default_provider and default_model.
    architect_provider: str | None = None
    architect_model: str | None = None

    @property
    def resolved_architect_provider(self) -> str:
        return self.architect_provider or self.default_provider

    @property
    def resolved_architect_model(self) -> str:
        return self.architect_model or self.default_model

    # What a new knowledge base starts on. Local and keyless by default, so a deployment
    # that configured no credentials can still build one and search it.
    default_embedding_provider: str = "fastembed"
    default_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # Where uploaded files live. The default is the path the ``kb_files`` volume is mounted on
    # in `docker-compose.yml`, and the volume is mounted into *both* the API and the worker on
    # purpose: one writes the file and the other reads it. Two separate volumes would leave
    # every document failing with a missing file, on a deployment that otherwise looks correct.
    # The stored name is generated by ``adapters.local_storage``; nothing under this root is
    # ever named by a request.
    knowledge_storage_root: str = "/data/files"

    # The two upload ceilings of §7.3.4, applied by the route that accepts the file.
    #
    # The size is the one with teeth: the bytes are read into the process before anything can
    # look at them, and a 20 MiB file is also minutes of embedding on the worker it shares
    # with every scheduled run. The per-base count is a bound on the same thing seen from the
    # other end — a base nobody meant to fill.
    document_max_bytes: int = 20 * 1024 * 1024
    documents_per_base: int = 200

    # The ingestion's own ceiling, separate from a run's and much larger.
    #
    # It shares a worker with ``execute_run`` (§5.4.1 and the phase 3 plan: separate queues are
    # Celery configuration that only pays for itself with volume). Sharing is what makes this
    # number necessary rather than optional: a 20 MiB PDF embedded on CPU is minutes of work,
    # and under the run's 600 s limit it would be killed halfway and recorded as a failure of
    # the document rather than of the limit. The prefetch of one keeps it from also reserving
    # runs it will not start meanwhile.
    ingestion_soft_time_limit: int = 1800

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

    # Langfuse (§5.7, D12), and all three are optional together. Tracing answers a question
    # the timeline cannot — how runs compare, rather than what one run did — and a deployment
    # that never asks it should not run an exporter.
    #
    # ``langfuse_host`` has **no default**, deliberately. Langfuse's own client falls back to
    # its cloud, and CA1 says nothing leaves the operator's machine unless they choose it: a
    # default here would make forgetting one line the difference between local telemetry and
    # every prompt this platform runs being posted to a third party.
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str | None = None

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
