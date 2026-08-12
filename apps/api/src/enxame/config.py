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

    anthropic_api_key: SecretStr
    database_url: str
    redis_url: str

    # ``NoDecode`` because pydantic-settings would otherwise read a list-typed setting as
    # JSON and reject `CORS_ORIGINS=https://enxame.example` outright — an env file is a
    # place for plain values, so the splitting is done below instead.
    cors_origins: Annotated[list[str], NoDecode] = DEFAULT_CORS_ORIGINS

    default_provider: str = "anthropic"
    default_model: str = "claude-opus-5"
    max_iterations: int = 15
    run_soft_time_limit: int = 600

    tool_timeout: int = 30
    tool_max_response_bytes: int = 1_048_576
    tool_allow_private_ips: bool = False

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
