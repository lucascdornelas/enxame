import os
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

TOOL_SECRET_PREFIX = "TOOL_SECRET_"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: SecretStr
    database_url: str
    redis_url: str

    default_provider: str = "anthropic"
    default_model: str = "claude-opus-5"
    max_iterations: int = 15
    run_soft_time_limit: int = 600

    tool_timeout: int = 30
    tool_max_response_bytes: int = 1_048_576
    tool_allow_private_ips: bool = False

    log_level: str = "INFO"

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
