import pytest

from enxame.config import Settings


def test_defaults_are_applied(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    settings = Settings(_env_file=None)

    assert settings.default_provider == "google"
    assert settings.default_model == "gemini-3.5-flash"
    assert settings.architect_provider is None
    assert settings.architect_model is None
    assert settings.resolved_architect_provider == "google"
    assert settings.resolved_architect_model == "gemini-3.5-flash"
    assert settings.max_iterations == 15
    assert settings.tool_timeout == 30
    assert settings.tool_allow_private_ips is False


def test_architect_settings_explicit_override(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("ARCHITECT_PROVIDER", "anthropic")
    monkeypatch.setenv("ARCHITECT_MODEL", "claude-sonnet-4-6")

    settings = Settings(_env_file=None)

    assert settings.architect_provider == "anthropic"
    assert settings.architect_model == "claude-sonnet-4-6"
    assert settings.resolved_architect_provider == "anthropic"
    assert settings.resolved_architect_model == "claude-sonnet-4-6"


def test_no_provider_key_is_required_to_boot(monkeypatch):
    """Neither key is mandatory any more, and that is the point of several providers.

    A deployment that uses Google has no reason to hold an Anthropic key, and demanding one
    would make the choice of provider a deployment-wide decision rather than a per-agent
    one. The refusal moved to where it can name what is missing: ``build_chat_model`` and
    the agent form both reject a provider whose key is absent, so the failure arrives with
    the environment variable's name attached instead of stopping the process at import.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    settings = Settings(_env_file=None)

    assert settings.anthropic_api_key is None
    assert settings.google_api_key is None


def test_the_database_url_is_still_required(monkeypatch):
    """The keys became optional; the things nothing can run without did not."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_tool_secret_lookup_requires_prefix(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("TOOL_SECRET_ACME", "secret-value")

    settings = Settings(_env_file=None)

    assert settings.tool_secret("TOOL_SECRET_ACME") == "secret-value"
    with pytest.raises(ValueError, match="TOOL_SECRET_"):
        settings.tool_secret("ANTHROPIC_API_KEY")


def test_tool_secret_missing_raises(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.delenv("TOOL_SECRET_MISSING", raising=False)

    settings = Settings(_env_file=None)

    with pytest.raises(ValueError, match="missing or empty"):
        settings.tool_secret("TOOL_SECRET_MISSING")


def test_tool_secret_empty_raises(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("TOOL_SECRET_EMPTY", "")

    settings = Settings(_env_file=None)

    with pytest.raises(ValueError, match="missing or empty"):
        settings.tool_secret("TOOL_SECRET_EMPTY")


def test_tool_secret_empty_name_raises(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    settings = Settings(_env_file=None)

    with pytest.raises(ValueError, match="TOOL_SECRET_"):
        settings.tool_secret("")
