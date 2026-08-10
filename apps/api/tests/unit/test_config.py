import pytest

from enxame.config import Settings


def test_defaults_are_applied(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    settings = Settings(_env_file=None)

    assert settings.default_model == "claude-opus-5"
    assert settings.max_iterations == 15
    assert settings.tool_timeout == 30
    assert settings.tool_allow_private_ips is False


def test_anthropic_key_is_required(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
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
