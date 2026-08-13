# enxame — Fase 1: Esqueleto Vertical — Plano de Implementação

> **Para trabalhadores agênticos:** SUB-SKILL OBRIGATÓRIA: use superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans para implementar este plano tarefa a tarefa. Os passos usam sintaxe de checkbox (`- [ ]`) para rastreamento.

**Objetivo:** Entregar o corte vertical completo da plataforma — `docker compose up` sobe tudo, e pela interface é possível cadastrar uma ferramenta HTTP, criar um agente, disparar manualmente e acompanhar a timeline da execução em tempo real.

**Arquitetura:** Backend Python em camadas (`domain` → `services` → `adapters`), com o LangGraph confinado na pasta `graph/` atrás do protocolo `AgentRuntime`. O executor traduz eventos do grafo para `AgentEvent` de domínio, que viram linhas em `run_steps` e mensagens SSE via Redis pub/sub. Frontend Next.js consome a API por route handlers.

**Stack:** Python 3.12, uv, FastAPI, SQLAlchemy 2.0 async, Alembic, Celery, Redis, Postgres 16 + pgvector, LangGraph, langchain-anthropic, Next.js 15, pytest + respx.

**Referência:** `docs/superpowers/specs/2026-08-09-enxame-design.md` (v2.1). Entregas F1.1 a F1.8 da §8.1.

**Escopo desta fase — o que NÃO entra:** gatilhos cron/webhook/encadeamento (Fase 2), bases de conhecimento e memória (Fase 3), custo e governança (Fase 4), subagentes (Fase 5), ferramenta `transform` (Fase 3). As tabelas e colunas dessas fases também não entram, com uma exceção deliberada: `tools.kind` e `tools.config` entram agora (D17).

> **Idioma no código — prevalece sobre os blocos abaixo.** Comentários, docstrings, mensagens de erro e de log são escritos em **inglês**, junto com os identificadores (`CLAUDE.md` § Language). Vários blocos de código deste plano foram redigidos com comentários em português; ao implementar, **traduza-os para inglês**. A lógica e os nomes permanecem exatamente como especificados — apenas a prosa dentro do código muda de idioma.

> **Isolamento de testes.** Testes que instanciam `Settings` devem passar `_env_file=None`, para que leiam apenas variáveis de ambiente e não um `.env` presente no disco. Sem isso, `monkeypatch.delenv` é silenciosamente ignorado quando existe um `.env` no diretório de trabalho, e o teste passa ou falha conforme a máquina. **`get_settings()` tem `@lru_cache`**, então `conftest.py` precisa de uma fixture `autouse` que chame `get_settings.cache_clear()` — do contrário o primeiro teste que tocar um adapter congela a configuração para toda a sessão.

> **A chave da API é `SecretStr`.** `anthropic_api_key` é `pydantic.SecretStr`, não `str`, para que `repr()` e serialização não vazem a credencial em logs ou tracebacks. Em quem consome, use `.get_secret_value()`.

---

## Estrutura de arquivos

```
enxame/
├── docker-compose.yml                     Task 20
├── .env.example                           Task 2
├── Makefile                               Task 20
├── apps/
│   ├── api/
│   │   ├── Dockerfile                     Task 20
│   │   ├── pyproject.toml                 Task 1
│   │   ├── alembic.ini                    Task 4
│   │   ├── alembic/
│   │   │   ├── env.py                     Task 4
│   │   │   └── versions/0001_initial.py   Task 4
│   │   ├── src/enxame/
│   │   │   ├── config.py                  Task 2   Settings
│   │   │   ├── domain/
│   │   │   │   ├── models.py              Task 3   entidades
│   │   │   │   ├── events.py              Task 3   AgentEvent
│   │   │   │   └── protocols.py           Task 3   ToolExecutor, AgentRuntime, EventBus
│   │   │   ├── db/
│   │   │   │   ├── base.py                Task 4   engine e sessão
│   │   │   │   ├── models.py              Task 4   mapeamento SQLAlchemy
│   │   │   │   └── repositories.py        Task 13  acesso a dados
│   │   │   ├── adapters/
│   │   │   │   ├── net_guard.py           Task 5   bloqueio de SSRF
│   │   │   │   ├── templating.py          Task 6   resolução de placeholders
│   │   │   │   ├── http_tool.py           Task 7   executor HTTP
│   │   │   │   ├── tool_dispatch.py       Task 8   despacho por kind
│   │   │   │   ├── chat_models.py         Task 10  fábrica de chat model
│   │   │   │   ├── langgraph_runtime.py   Task 12  AgentRuntime
│   │   │   │   └── redis_bus.py           Task 15  EventBus
│   │   │   ├── graph/
│   │   │   │   ├── state.py               Task 10  AgentState
│   │   │   │   ├── tools.py               Task 9   JSON Schema → StructuredTool
│   │   │   │   └── builder.py             Task 10  StateGraph
│   │   │   ├── services/
│   │   │   │   ├── run_executor.py        Task 14  orquestração da execução
│   │   │   │   └── db_run_store.py        Task 16  RunStore sobre SQLAlchemy
│   │   │   ├── tasks/
│   │   │   │   ├── celery_app.py          Task 16
│   │   │   │   └── runs.py                Task 16  execute_run
│   │   │   └── api/
│   │   │       ├── main.py                Task 17
│   │   │       ├── deps.py                Task 17
│   │   │       ├── schemas.py             Task 17
│   │   │       └── routes/
│   │   │           ├── tools.py           Task 17
│   │   │           ├── agents.py          Task 18
│   │   │           └── runs.py            Task 19
│   │   └── tests/
│   │       ├── conftest.py                Task 1
│   │       ├── fakes.py                   Task 11  FakeChatModel, FakeAgentRuntime
│   │       ├── unit/
│   │       └── integration/
│   └── web/                               Tasks 21-23
└── docs/
```

**Responsabilidade por unidade.** `net_guard` decide se um endereço pode ser acessado e não conhece HTTP. `templating` resolve placeholders e não conhece rede. `http_tool` compõe os dois e executa. `tool_dispatch` escolhe o executor pelo `kind` e não conhece nenhum deles em detalhe. Essa separação é o que permite testar o bloqueio de SSRF sem subir servidor.

---

## Task 1: Scaffold do projeto Python

**Arquivos:**
- Criar: `apps/api/pyproject.toml`
- Criar: `apps/api/tests/conftest.py`
- Criar: `apps/api/src/enxame/__init__.py`

- [ ] **Passo 1: Criar a estrutura de diretórios**

```bash
mkdir -p apps/api/src/enxame/{domain,db,adapters,graph,services,tasks,api/routes}
mkdir -p apps/api/tests/{unit,integration}
touch apps/api/src/enxame/__init__.py
for d in domain db adapters graph services tasks api api/routes; do
  touch "apps/api/src/enxame/$d/__init__.py"
done
touch apps/api/tests/__init__.py
```

- [ ] **Passo 2: Escrever o `pyproject.toml`**

```toml
[project]
name = "enxame"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.32",
    "pydantic>=2.9",
    "pydantic-settings>=2.6",
    "sqlalchemy[asyncio]>=2.0",
    "asyncpg>=0.30",
    "alembic>=1.14",
    "celery[redis]>=5.4",
    "redis>=5.2",
    "httpx>=0.27",
    "jmespath>=1.0",
    "structlog>=24.4",
    "langgraph>=0.3",
    "langchain-core>=0.3",
    "langchain-anthropic>=0.3",
    "sse-starlette>=2.1",
]

[dependency-groups]
dev = [
    "pytest>=8.3",
    "pytest-asyncio>=0.24",
    "respx>=0.21",
    "ruff>=0.8",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/enxame"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
pythonpath = ["src"]

[tool.ruff]
line-length = 100
target-version = "py312"
```

- [ ] **Passo 3: Criar o `conftest.py` mínimo**

```python
# apps/api/tests/conftest.py
import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
```

- [ ] **Passo 4: Instalar e verificar**

Executar:
```bash
cd apps/api && uv sync
uv run pytest -q
```
Esperado: `no tests ran` sem erro de importação ou de resolução de dependências.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/pyproject.toml apps/api/uv.lock apps/api/tests apps/api/src
git commit -m "chore: scaffold do projeto Python com uv"
```

---

## Task 2: Configuração

**Arquivos:**
- Criar: `apps/api/src/enxame/config.py`
- Criar: `.env.example`
- Testar: `apps/api/tests/unit/test_config.py`

- [ ] **Passo 1: Escrever o teste que falha**

```python
# apps/api/tests/unit/test_config.py
import pytest

from enxame.config import Settings


def test_defaults_are_applied(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    settings = Settings()

    assert settings.default_model == "claude-opus-5"
    assert settings.max_iterations == 15
    assert settings.tool_timeout == 30
    assert settings.tool_allow_private_ips is False


def test_anthropic_key_is_required(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    with pytest.raises(ValueError):
        Settings()


def test_tool_secret_lookup_requires_prefix(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("TOOL_SECRET_ACME", "segredo")

    settings = Settings()

    assert settings.tool_secret("TOOL_SECRET_ACME") == "segredo"
    with pytest.raises(ValueError, match="TOOL_SECRET_"):
        settings.tool_secret("ANTHROPIC_API_KEY")
```

- [ ] **Passo 2: Rodar o teste e confirmar que falha**

Executar: `cd apps/api && uv run pytest tests/unit/test_config.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'enxame.config'`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/config.py
import os
from functools import lru_cache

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
        """Lê um segredo de ferramenta.

        O prefixo obrigatório é a fronteira de segurança: sem ele, uma ferramenta
        cadastrada poderia referenciar ANTHROPIC_API_KEY e exfiltrá-la.
        """
        if not env_name.startswith(TOOL_SECRET_PREFIX):
            raise ValueError(
                f"segredo de ferramenta deve usar o prefixo {TOOL_SECRET_PREFIX}: {env_name}"
            )
        value = os.environ.get(env_name)
        if value is None:
            raise ValueError(f"variável de ambiente ausente: {env_name}")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- [ ] **Passo 4: Rodar o teste e confirmar que passa**

Executar: `cd apps/api && uv run pytest tests/unit/test_config.py -v`
Esperado: 3 passed.

- [ ] **Passo 5: Escrever o `.env.example`**

```bash
# .env.example
# Única credencial obrigatória
ANTHROPIC_API_KEY=

DATABASE_URL=postgresql+asyncpg://enxame:enxame@postgres:5432/enxame
REDIS_URL=redis://redis:6379/0

DEFAULT_PROVIDER=anthropic
DEFAULT_MODEL=claude-opus-5
MAX_ITERATIONS=15
RUN_SOFT_TIME_LIMIT=600

TOOL_TIMEOUT=30
TOOL_MAX_RESPONSE_BYTES=1048576
# Apenas para desenvolvimento local. Nunca ative fora dele.
TOOL_ALLOW_PRIVATE_IPS=false

LOG_LEVEL=INFO

# Segredos de ferramentas exigem este prefixo:
# TOOL_SECRET_EXEMPLO=
```

- [ ] **Passo 6: Commit**

```bash
git add apps/api/src/enxame/config.py apps/api/tests/unit/test_config.py .env.example
git commit -m "feat: configuração com prefixo obrigatório para segredos de ferramenta"
```

---

## Task 3: Domínio — entidades, eventos e protocolos

**Arquivos:**
- Criar: `apps/api/src/enxame/domain/models.py`
- Criar: `apps/api/src/enxame/domain/events.py`
- Criar: `apps/api/src/enxame/domain/protocols.py`
- Testar: `apps/api/tests/unit/test_domain_models.py`

- [ ] **Passo 1: Escrever o teste que falha**

```python
# apps/api/tests/unit/test_domain_models.py
import pytest

from enxame.domain.models import HttpToolConfig, Tool, ToolKind


def test_http_config_rejects_non_https_url():
    with pytest.raises(ValueError, match="https"):
        HttpToolConfig(method="GET", url_template="http://exemplo.com/x")


def test_http_config_accepts_https():
    config = HttpToolConfig(method="GET", url_template="https://exemplo.com/x")
    assert config.timeout_seconds == 30


def test_tool_parses_config_by_kind():
    tool = Tool(
        id="0192f0c0-0000-7000-8000-000000000001",
        kind=ToolKind.HTTP,
        name="get_order",
        description="Consulta um pedido. Use quando o usuário citar número de pedido.",
        input_schema={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
        config={"method": "GET", "url_template": "https://api.exemplo.com/o/{order_id}"},
    )
    assert isinstance(tool.parsed_config(), HttpToolConfig)


def test_tool_rejects_input_schema_that_is_not_object():
    with pytest.raises(ValueError, match="type: object"):
        Tool(
            id="0192f0c0-0000-7000-8000-000000000002",
            kind=ToolKind.HTTP,
            name="ruim",
            description="x",
            input_schema={"type": "string"},
            config={"method": "GET", "url_template": "https://exemplo.com"},
        )
```

- [ ] **Passo 2: Rodar o teste e confirmar que falha**

Executar: `cd apps/api && uv run pytest tests/unit/test_domain_models.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'enxame.domain.models'`.

- [ ] **Passo 3: Implementar as entidades**

```python
# apps/api/src/enxame/domain/models.py
from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class ToolKind(StrEnum):
    HTTP = "http"
    TRANSFORM = "transform"          # implementado na Fase 3


class AuthType(StrEnum):
    NONE = "none"
    BEARER = "bearer"
    HEADER = "header"
    QUERY = "query"


class ToolAuth(BaseModel):
    type: AuthType = AuthType.NONE
    secret_env: str | None = None
    param: str | None = None

    @model_validator(mode="after")
    def check_required_fields(self) -> ToolAuth:
        if self.type is AuthType.NONE:
            return self
        if not self.secret_env:
            raise ValueError(f"auth.secret_env é obrigatório para type={self.type}")
        if self.type in (AuthType.HEADER, AuthType.QUERY) and not self.param:
            raise ValueError(f"auth.param é obrigatório para type={self.type}")
        return self


class HttpToolConfig(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    url_template: str
    headers: dict[str, str] = Field(default_factory=dict)
    body_template: dict[str, Any] | None = None
    auth: ToolAuth = Field(default_factory=ToolAuth)
    response_path: str | None = None
    timeout_seconds: int = 30

    @field_validator("url_template")
    @classmethod
    def must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("url_template deve usar https")
        return value


CONFIG_BY_KIND: dict[ToolKind, type[BaseModel]] = {
    ToolKind.HTTP: HttpToolConfig,
}


class Tool(BaseModel):
    id: str
    kind: ToolKind
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    @field_validator("input_schema")
    @classmethod
    def schema_must_be_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        if value.get("type") != "object":
            raise ValueError("input_schema deve ser type: object")
        if "properties" not in value:
            raise ValueError("input_schema deve declarar properties")
        return value

    @model_validator(mode="after")
    def config_must_match_kind(self) -> Tool:
        self.parsed_config()
        return self

    def parsed_config(self) -> BaseModel:
        model = CONFIG_BY_KIND.get(self.kind)
        if model is None:
            raise ValueError(f"kind sem configuração suportada nesta fase: {self.kind}")
        return model.model_validate(self.config)


class Agent(BaseModel):
    id: str
    name: str
    objective: str
    guidance: str | None = None
    provider: str = "anthropic"
    model: str = "claude-opus-5"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 15
    status: Literal["active", "paused"] = "active"
    paused_reason: str | None = None
    tools: list[Tool] = Field(default_factory=list)

    def system_prompt(self) -> str:
        blocks = [self.objective]
        if self.guidance:
            blocks.append(self.guidance)
        return "\n\n".join(blocks)


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXHAUSTED = "exhausted"
    CANCELLED = "cancelled"
```

- [ ] **Passo 4: Implementar os eventos de domínio**

```python
# apps/api/src/enxame/domain/events.py
from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class StepType(StrEnum):
    THINKING = "thinking"
    TEXT = "text"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    RETRIEVAL = "retrieval"
    DELEGATION = "delegation"
    DELEGATION_RESULT = "delegation_result"
    ERROR = "error"


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


class AgentEvent(BaseModel):
    """Evento de domínio emitido pelo runtime.

    Nenhum tipo do LangGraph atravessa esta fronteira (invariante I2 do spec).
    """

    type: StepType
    iteration: int
    payload: dict[str, Any] = Field(default_factory=dict)
    usage: Usage = Field(default_factory=Usage)
    duration_ms: int | None = None
```

- [ ] **Passo 5: Implementar os protocolos**

```python
# apps/api/src/enxame/domain/protocols.py
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, Tool


class ToolResult(Protocol):
    content: str
    is_error: bool


@runtime_checkable
class ToolExecutor(Protocol):
    async def execute(self, tool: Tool, payload: dict[str, Any]) -> "ExecutedTool": ...


class ExecutedTool(Protocol):
    content: str
    is_error: bool
    status_code: int | None


@runtime_checkable
class AgentRuntime(Protocol):
    def stream(self, agent: Agent, user_input: str) -> AsyncIterator[AgentEvent]: ...

    @property
    def final_output(self) -> str: ...


@runtime_checkable
class EventBus(Protocol):
    async def publish(self, run_id: str, event: AgentEvent) -> None: ...

    def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]: ...
```

- [ ] **Passo 6: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_domain_models.py -v`
Esperado: 4 passed.

- [ ] **Passo 7: Commit**

```bash
git add apps/api/src/enxame/domain apps/api/tests/unit/test_domain_models.py
git commit -m "feat: entidades, eventos e protocolos de domínio"
```

---

## Task 4: Banco de dados e migração inicial

**Arquivos:**
- Criar: `apps/api/src/enxame/db/base.py`
- Criar: `apps/api/src/enxame/db/models.py`
- Criar: `apps/api/alembic.ini`
- Criar: `apps/api/alembic/env.py`
- Criar: `apps/api/alembic/versions/0001_initial.py`

- [ ] **Passo 1: Escrever `db/base.py`**

```python
# apps/api/src/enxame/db/base.py
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from enxame.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_session_factory = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory
```

- [ ] **Passo 2: Escrever o mapeamento SQLAlchemy**

```python
# apps/api/src/enxame/db/models.py
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from enxame.db.base import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class ToolRow(Base):
    __tablename__ = "tools"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentRow(Base):
    __tablename__ = "agents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    guidance: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="anthropic")
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="claude-opus-5")
    provider_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    max_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    paused_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    tools: Mapped[list[ToolRow]] = relationship(secondary="agent_tools", lazy="selectin")


class AgentToolRow(Base):
    __tablename__ = "agent_tools"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tools.id", ondelete="RESTRICT"), primary_key=True
    )


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    input: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_cents: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("idx_runs_agent_created", "agent_id", "created_at"),)


class RunStepRow(Base):
    __tablename__ = "run_steps"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    parent_step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("run_steps.id", ondelete="CASCADE")
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("run_id", "ordinal", name="uq_run_steps_ordinal"),)
```

- [ ] **Passo 3: Configurar o Alembic**

```ini
; apps/api/alembic.ini
[alembic]
script_location = alembic
prepend_sys_path = src

[loggers]
keys = root

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console
qualname =

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
```

```python
# apps/api/alembic/env.py
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from enxame.config import get_settings
from enxame.db.base import Base
from enxame.db import models  # noqa: F401  garante o registro do metadata

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=get_settings().database_url, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def _do_run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_do_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
```

- [ ] **Passo 4: Escrever a migração inicial**

```python
# apps/api/alembic/versions/0001_initial.py
"""tabelas da Fase 1

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "tools",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("input_schema", postgresql.JSONB, nullable=False),
        sa.Column("config", postgresql.JSONB, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "agents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("objective", sa.Text, nullable=False),
        sa.Column("guidance", sa.Text),
        sa.Column("provider", sa.String(32), nullable=False, server_default="anthropic"),
        sa.Column("model", sa.String(64), nullable=False, server_default="claude-opus-5"),
        sa.Column("provider_params", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("max_iterations", sa.Integer, nullable=False, server_default="15"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("paused_reason", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "agent_tools",
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tool_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tools.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )

    op.create_table(
        "runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("input", sa.Text, nullable=False),
        sa.Column("output", sa.Text),
        sa.Column("error", sa.Text),
        sa.Column("iterations", sa.Integer, nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("cost_cents", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("idx_runs_agent_created", "runs", ["agent_id", "created_at"])

    op.create_table(
        "run_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_step_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("run_steps.id", ondelete="CASCADE"),
        ),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("iteration", sa.Integer, nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("run_id", "ordinal", name="uq_run_steps_ordinal"),
    )


def downgrade() -> None:
    op.drop_table("run_steps")
    op.drop_index("idx_runs_agent_created", table_name="runs")
    op.drop_table("runs")
    op.drop_table("agent_tools")
    op.drop_table("agents")
    op.drop_table("tools")
```

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/db apps/api/alembic apps/api/alembic.ini
git commit -m "feat: mapeamento SQLAlchemy e migração inicial"
```

> A migração é validada contra um Postgres real na Task 20, quando o compose existir.

---

## Task 5: Guarda de rede contra SSRF

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/net_guard.py`
- Testar: `apps/api/tests/unit/test_net_guard.py`

Esta é a unidade de maior risco da fase. Testes primeiro, e por vetor.

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_net_guard.py
import pytest

from enxame.adapters.net_guard import BlockedAddressError, resolve_and_validate


class FakeResolver:
    """Substitui a resolução de DNS para tornar os testes determinísticos e offline."""

    def __init__(self, mapping: dict[str, list[str]]):
        self.mapping = mapping

    def __call__(self, host: str) -> list[str]:
        return self.mapping[host]


def test_blocks_cloud_metadata_endpoint():
    resolver = FakeResolver({"metadata.local": ["169.254.169.254"]})
    with pytest.raises(BlockedAddressError, match="link-local"):
        resolve_and_validate("metadata.local", resolver=resolver, allow_private=False)


def test_blocks_loopback():
    resolver = FakeResolver({"localhost": ["127.0.0.1"]})
    with pytest.raises(BlockedAddressError, match="loopback"):
        resolve_and_validate("localhost", resolver=resolver, allow_private=False)


def test_blocks_ipv6_loopback():
    resolver = FakeResolver({"v6.local": ["::1"]})
    with pytest.raises(BlockedAddressError, match="loopback"):
        resolve_and_validate("v6.local", resolver=resolver, allow_private=False)


def test_blocks_private_range():
    resolver = FakeResolver({"interno.local": ["10.0.0.5"]})
    with pytest.raises(BlockedAddressError, match="privado"):
        resolve_and_validate("interno.local", resolver=resolver, allow_private=False)


def test_blocks_when_any_resolved_address_is_private():
    """DNS que devolve um endereço público e um privado deve ser rejeitado."""
    resolver = FakeResolver({"misto.local": ["93.184.216.34", "192.168.1.1"]})
    with pytest.raises(BlockedAddressError, match="privado"):
        resolve_and_validate("misto.local", resolver=resolver, allow_private=False)


def test_allows_public_address_and_returns_it():
    resolver = FakeResolver({"exemplo.com": ["93.184.216.34"]})
    assert resolve_and_validate("exemplo.com", resolver=resolver, allow_private=False) == (
        "93.184.216.34"
    )


def test_allow_private_flag_permits_local_development():
    resolver = FakeResolver({"localhost": ["127.0.0.1"]})
    assert resolve_and_validate("localhost", resolver=resolver, allow_private=True) == "127.0.0.1"
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_net_guard.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'enxame.adapters.net_guard'`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/adapters/net_guard.py
from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable


class BlockedAddressError(Exception):
    """Endereço recusado pela política de rede das ferramentas."""


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None)
    return [info[4][0] for info in infos]


def _classify(address: str) -> str | None:
    """Devolve o motivo do bloqueio, ou None se o endereço for aceitável."""
    ip = ipaddress.ip_address(address)
    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link-local"
    if ip.is_multicast:
        return "multicast"
    if ip.is_reserved or ip.is_unspecified:
        return "reservado"
    if ip.is_private:
        return "privado"
    return None


def resolve_and_validate(
    host: str,
    *,
    resolver: Callable[[str], list[str]] | None = None,
    allow_private: bool = False,
) -> str:
    """Resolve o host e devolve um IP validado.

    Devolver o IP — em vez de apenas aprovar o hostname — é o que fecha a janela de
    DNS rebinding: quem chama conecta a este endereço, sem uma segunda resolução.
    """
    resolve = resolver or _default_resolver
    try:
        addresses = resolve(host)
    except socket.gaierror as exc:
        raise BlockedAddressError(f"falha ao resolver {host}: {exc}") from exc

    if not addresses:
        raise BlockedAddressError(f"nenhum endereço resolvido para {host}")

    if allow_private:
        return addresses[0]

    for address in addresses:
        reason = _classify(address)
        if reason is not None:
            raise BlockedAddressError(
                f"{host} resolve para endereço {reason} ({address}); acesso bloqueado"
            )

    return addresses[0]
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_net_guard.py -v`
Esperado: 7 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/adapters/net_guard.py apps/api/tests/unit/test_net_guard.py
git commit -m "feat: guarda de rede contra SSRF com validação por endereço resolvido"
```

---

## Task 6: Resolução de templates de ferramenta

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/templating.py`
- Testar: `apps/api/tests/unit/test_templating.py`

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_templating.py
import pytest

from enxame.adapters.templating import MissingPlaceholderError, render_json, render_url


def test_renders_path_parameter():
    assert render_url("https://api.x.com/o/{id}", {"id": "42"}) == "https://api.x.com/o/42"


def test_percent_encodes_values():
    url = render_url("https://api.x.com/s/{q}", {"q": "a b/c"})
    assert url == "https://api.x.com/s/a%20b%2Fc"


def test_value_cannot_inject_extra_path_segments_unencoded():
    """Uma barra no valor vira %2F e não cria segmento novo de caminho."""
    url = render_url("https://api.x.com/o/{id}", {"id": "../admin"})
    assert "/o/..%2Fadmin" in url


def test_missing_placeholder_raises():
    with pytest.raises(MissingPlaceholderError, match="id"):
        render_url("https://api.x.com/o/{id}", {})


def test_renders_nested_json_body():
    body = render_json({"pedido": {"numero": "{id}"}, "fixo": 1}, {"id": "42"})
    assert body == {"pedido": {"numero": "42"}, "fixo": 1}


def test_json_rendering_does_not_change_structure():
    """O input preenche valores; não pode introduzir chaves novas."""
    body = render_json({"a": "{v}"}, {"v": '{"b": 2}'})
    assert body == {"a": '{"b": 2}'}
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_templating.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/adapters/templating.py
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class MissingPlaceholderError(Exception):
    """Placeholder do template ausente no input da ferramenta."""


def _lookup(name: str, values: dict[str, Any]) -> str:
    if name not in values:
        raise MissingPlaceholderError(f"placeholder ausente no input: {name}")
    return str(values[name])


def render_url(template: str, values: dict[str, Any]) -> str:
    """Resolve placeholders com percent-encoding.

    O encoding impede que um valor introduza segmentos de caminho ou parâmetros.
    """
    return PLACEHOLDER.sub(lambda m: quote(_lookup(m.group(1), values), safe=""), template)


def render_text(template: str, values: dict[str, Any]) -> str:
    """Resolve placeholders sem encoding — para headers e valores de corpo."""
    return PLACEHOLDER.sub(lambda m: _lookup(m.group(1), values), template)


def render_json(template: Any, values: dict[str, Any]) -> Any:
    """Resolve placeholders em valores de uma estrutura JSON.

    A estrutura é preservada: chaves não são interpretadas e nenhum valor
    renderizado é reparseado como JSON.
    """
    if isinstance(template, str):
        return render_text(template, values)
    if isinstance(template, dict):
        return {key: render_json(value, values) for key, value in template.items()}
    if isinstance(template, list):
        return [render_json(item, values) for item in template]
    return template
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_templating.py -v`
Esperado: 6 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/adapters/templating.py apps/api/tests/unit/test_templating.py
git commit -m "feat: resolução de templates com encoding e preservação de estrutura"
```

---

## Task 7: Executor de ferramenta HTTP

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/pinned_transport.py`
- Criar: `apps/api/src/enxame/adapters/http_tool.py`
- Testar: `apps/api/tests/unit/test_pinned_transport.py`
- Testar: `apps/api/tests/unit/test_http_tool.py`

> **Quatro correções descobertas durante a implementação** (além da janela de rebinding, abaixo):
>
> 1. **`params=` substitui a query string, não mescla.** `client.request(..., params=...)` descarta a query do template — uma ferramenta com `url_template=".../o/{id}?verbose=1"` e auth por query perderia o `verbose=1`. Use `httpx.URL(url).copy_merge_params(params)`.
> 2. **A truncagem deve preceder a extração.** Truncar `raw` e depois extrair de `response.json()` (corpo completo) não limita o que chega ao modelo. O teto se aplica ao conteúdo final.
> 3. **O teto de tamanho vale na ingestão.** `response.text` carrega tudo em memória antes de truncar; como a URL é cadastrada pelo usuário, um endpoint de dump derruba o worker. Leia com `client.stream()` e aborte ao cruzar o limite.
> 4. **`settings.tool_timeout` é teto, não decoração.** Sem `min(config.timeout_seconds, settings.tool_timeout)`, uma ferramenta cadastrada com `timeout_seconds: 3600` prende um worker por uma hora.
>
> **Correção ao plano original — fechamento da janela de DNS rebinding.**
>
> A primeira versão desta task validava o hostname com `resolve_and_validate` e em seguida entregava a **URL** ao `httpx`, que resolvia o nome outra vez. Entre as duas resoluções o DNS pode responder diferente: um domínio que alterna entre um IP público e `169.254.169.254` passa pela validação e a conexão vai para o metadata service. Isso anula a razão de existir da Task 5, e contradiz o que o spec promete em §7.3.1 passo 3.
>
> A correção é um `PinnedTransport`: uma subclasse de `httpx.AsyncHTTPTransport` que conecta ao **IP já validado**, mantendo o hostname na URL para que SNI e validação de certificado TLS continuem corretos. Conectar por IP com `Host` manual fecharia a janela, mas quebraria a verificação do certificado — trocaria uma vulnerabilidade por outra.

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_http_tool.py
import httpx
import pytest
import respx

from enxame.adapters.http_tool import HttpToolExecutor
from enxame.domain.models import Tool, ToolKind

SCHEMA = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}


def make_tool(**config_overrides) -> Tool:
    config = {"method": "GET", "url_template": "https://api.x.com/o/{id}"}
    config.update(config_overrides)
    return Tool(
        id="0192f0c0-0000-7000-8000-000000000010",
        kind=ToolKind.HTTP,
        name="get_order",
        description="Consulta pedido",
        input_schema=SCHEMA,
        config=config,
    )


def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


@respx.mock
async def test_successful_call_returns_body():
    respx.get("https://api.x.com/o/42").mock(
        return_value=httpx.Response(200, json={"status": "entregue"})
    )
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(), {"id": "42"})

    assert result.is_error is False
    assert result.status_code == 200
    assert "entregue" in result.content


@respx.mock
async def test_response_path_extracts_slice():
    respx.get("https://api.x.com/o/42").mock(
        return_value=httpx.Response(200, json={"data": {"items": [1, 2, 3]}})
    )
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(response_path="data.items"), {"id": "42"})

    assert result.content == "[1, 2, 3]"


@respx.mock
async def test_server_error_is_returned_as_tool_error_not_exception():
    respx.get("https://api.x.com/o/42").mock(return_value=httpx.Response(503, text="indisponível"))
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(), {"id": "42"})

    assert result.is_error is True
    assert result.status_code == 503


@respx.mock
async def test_timeout_is_returned_as_tool_error():
    respx.get("https://api.x.com/o/42").mock(side_effect=httpx.ConnectTimeout("estourou"))
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(), {"id": "42"})

    assert result.is_error is True
    assert "timeout" in result.content.lower()


@respx.mock
async def test_redirect_is_not_followed():
    respx.get("https://api.x.com/o/42").mock(
        return_value=httpx.Response(302, headers={"location": "https://interno.local/x"})
    )
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(), {"id": "42"})

    assert result.is_error is True
    assert result.status_code == 302


@respx.mock
async def test_oversized_response_is_truncated():
    respx.get("https://api.x.com/o/42").mock(return_value=httpx.Response(200, text="x" * 5000))
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=100)

    result = await executor.execute(make_tool(), {"id": "42"})

    assert len(result.content) <= 200
    assert "truncad" in result.content.lower()


async def test_private_address_is_blocked_before_any_request():
    def private_resolver(host: str) -> list[str]:
        return ["169.254.169.254"]

    executor = HttpToolExecutor(resolver=private_resolver, max_response_bytes=1024)

    result = await executor.execute(
        make_tool(url_template="https://metadata.local/latest"), {"id": "1"}
    )

    assert result.is_error is True
    assert "bloqueado" in result.content.lower()


async def test_missing_placeholder_is_returned_as_tool_error():
    executor = HttpToolExecutor(resolver=public_resolver, max_response_bytes=1024)

    result = await executor.execute(make_tool(), {})

    assert result.is_error is True
    assert "id" in result.content
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_http_tool.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/adapters/http_tool.py
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
import jmespath

from enxame.adapters.net_guard import BlockedAddressError, resolve_and_validate
from enxame.adapters.templating import (
    MissingPlaceholderError,
    render_header_value,
    render_json,
    render_url,
)
from enxame.config import get_settings
from enxame.domain.models import AuthType, HttpToolConfig, Tool


@dataclass(slots=True)
class ExecutionResult:
    content: str
    is_error: bool
    status_code: int | None = None


class HttpToolExecutor:
    """Executa ferramentas do tipo `http`.

    Nunca propaga exceção: toda falha vira resultado marcado como erro (invariante I1),
    para que o agente possa se adaptar em vez de derrubar a execução.
    """

    def __init__(
        self,
        *,
        resolver: Callable[[str], list[str]] | None = None,
        max_response_bytes: int | None = None,
        allow_private: bool | None = None,
    ) -> None:
        settings = get_settings()
        self._resolver = resolver
        self._max_bytes = max_response_bytes or settings.tool_max_response_bytes
        self._allow_private = (
            settings.tool_allow_private_ips if allow_private is None else allow_private
        )

    async def execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutionResult:
        try:
            config = HttpToolConfig.model_validate(tool.config)
            url = render_url(config.url_template, payload)
            # render_header_value rejects CR/LF: httpx accepts a forged header at
            # build_request time, so the guard has to live on our side.
            headers = {k: render_header_value(v, payload) for k, v in config.headers.items()}
            body = render_json(config.body_template, payload) if config.body_template else None
            params: dict[str, str] = {}
            self._apply_auth(config, headers, params)
        except MissingPlaceholderError as exc:
            return ExecutionResult(content=f"Erro de input: {exc}", is_error=True)
        except ValueError as exc:
            return ExecutionResult(content=f"Configuração inválida: {exc}", is_error=True)

        host = urlparse(url).hostname or ""
        try:
            validated_ip = resolve_and_validate(
                host, resolver=self._resolver, allow_private=self._allow_private
            )
        except BlockedAddressError as exc:
            return ExecutionResult(content=f"Blocked address: {exc}", is_error=True)

        # PinnedTransport connects to the address we validated, instead of letting
        # httpx resolve the hostname a second time (§7.3.1 step 3). The URL keeps the
        # hostname so SNI and certificate validation stay intact.
        try:
            async with httpx.AsyncClient(
                transport=PinnedTransport(validated_ip),
                follow_redirects=False,
                timeout=config.timeout_seconds,
            ) as client:
                response = await client.request(
                    config.method, url, headers=headers, params=params or None, json=body
                )
        except httpx.TimeoutException as exc:
            return ExecutionResult(content=f"Timeout ao chamar a ferramenta: {exc}", is_error=True)
        except httpx.HTTPError as exc:
            return ExecutionResult(content=f"Falha de rede: {exc}", is_error=True)

        return self._build_result(response, config)

    def _apply_auth(
        self, config: HttpToolConfig, headers: dict[str, str], params: dict[str, str]
    ) -> None:
        auth = config.auth
        if auth.type is AuthType.NONE:
            return
        secret = get_settings().tool_secret(auth.secret_env or "")
        if auth.type is AuthType.BEARER:
            headers["Authorization"] = f"Bearer {secret}"
        elif auth.type is AuthType.HEADER:
            headers[auth.param or ""] = secret
        elif auth.type is AuthType.QUERY:
            params[auth.param or ""] = secret

    def _build_result(self, response: httpx.Response, config: HttpToolConfig) -> ExecutionResult:
        if 300 <= response.status_code < 400:
            return ExecutionResult(
                content=(
                    "Redirecionamento não seguido por política de segurança "
                    f"(status {response.status_code})."
                ),
                is_error=True,
                status_code=response.status_code,
            )

        raw = response.text
        truncated = False
        if len(raw.encode()) > self._max_bytes:
            raw = raw.encode()[: self._max_bytes].decode(errors="ignore")
            truncated = True

        if response.status_code >= 400:
            return ExecutionResult(
                content=f"A ferramenta respondeu {response.status_code}: {raw}",
                is_error=True,
                status_code=response.status_code,
            )

        content = self._extract(raw, response, config)
        if truncated:
            content += "\n\n[resposta truncada por exceder o limite de tamanho]"
        return ExecutionResult(content=content, is_error=False, status_code=response.status_code)

    def _extract(self, raw: str, response: httpx.Response, config: HttpToolConfig) -> str:
        if not config.response_path:
            return raw
        try:
            extracted = jmespath.search(config.response_path, response.json())
        except (json.JSONDecodeError, ValueError):
            return raw
        return json.dumps(extracted, ensure_ascii=False)
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_http_tool.py -v`
Esperado: 8 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/adapters/http_tool.py apps/api/tests/unit/test_http_tool.py
git commit -m "feat: executor de ferramenta HTTP com falhas como resultado, não exceção"
```

---

## Task 8: Despacho de ferramenta por tipo

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/tool_dispatch.py`
- Testar: `apps/api/tests/unit/test_tool_dispatch.py`

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_tool_dispatch.py
import pytest

from enxame.adapters.http_tool import ExecutionResult
from enxame.adapters.tool_dispatch import ToolDispatcher
from enxame.domain.models import Tool, ToolKind

SCHEMA = {"type": "object", "properties": {}, "required": []}


class RecordingHttpExecutor:
    def __init__(self):
        self.calls = []

    async def execute(self, tool, payload):
        self.calls.append((tool.name, payload))
        return ExecutionResult(content="ok", is_error=False, status_code=200)


def http_tool() -> Tool:
    return Tool(
        id="0192f0c0-0000-7000-8000-000000000020",
        kind=ToolKind.HTTP,
        name="t",
        description="d",
        input_schema=SCHEMA,
        config={"method": "GET", "url_template": "https://x.com/a"},
    )


async def test_routes_http_kind_to_http_executor():
    http = RecordingHttpExecutor()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: http})

    result = await dispatcher.execute(http_tool(), {"a": 1})

    assert result.content == "ok"
    assert http.calls == [("t", {"a": 1})]


async def test_unknown_kind_returns_tool_error():
    dispatcher = ToolDispatcher(executors={})

    result = await dispatcher.execute(http_tool(), {})

    assert result.is_error is True
    assert "http" in result.content


async def test_disabled_tool_returns_tool_error():
    http = RecordingHttpExecutor()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: http})
    tool = http_tool()
    tool.enabled = False

    result = await dispatcher.execute(tool, {})

    assert result.is_error is True
    assert http.calls == []
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_tool_dispatch.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/adapters/tool_dispatch.py
from __future__ import annotations

from typing import Any, Protocol

from enxame.adapters.http_tool import ExecutionResult
from enxame.domain.models import Tool, ToolKind


class KindExecutor(Protocol):
    async def execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutionResult: ...


class ToolDispatcher:
    """Escolhe o executor pelo `kind` da ferramenta.

    Adicionar um tipo novo (por exemplo `transform`, na Fase 3) é registrar mais
    uma entrada no mapa — nenhum outro ponto do sistema muda.
    """

    def __init__(self, executors: dict[ToolKind, KindExecutor]) -> None:
        self._executors = executors

    async def execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutionResult:
        if not tool.enabled:
            return ExecutionResult(
                content=f"A ferramenta '{tool.name}' está desativada.", is_error=True
            )
        executor = self._executors.get(tool.kind)
        if executor is None:
            return ExecutionResult(
                content=f"Tipo de ferramenta não suportado nesta versão: {tool.kind}",
                is_error=True,
            )
        return await executor.execute(tool, payload)
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_tool_dispatch.py -v`
Esperado: 3 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/adapters/tool_dispatch.py apps/api/tests/unit/test_tool_dispatch.py
git commit -m "feat: despacho de ferramenta por kind"
```

---

## Task 9: Ferramentas dinâmicas — JSON Schema para StructuredTool

**Arquivos:**
- Criar: `apps/api/src/enxame/graph/tools.py`
- Testar: `apps/api/tests/unit/test_graph_tools.py`

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_graph_tools.py
from enxame.adapters.http_tool import ExecutionResult
from enxame.domain.models import Tool, ToolKind
from enxame.graph.tools import build_structured_tools, schema_cache_key

SCHEMA = {
    "type": "object",
    "properties": {
        "order_id": {"type": "string", "description": "número do pedido"},
        "detalhado": {"type": "boolean"},
    },
    "required": ["order_id"],
}


class StubDispatcher:
    def __init__(self):
        self.calls = []

    async def execute(self, tool, payload):
        self.calls.append((tool.name, payload))
        return ExecutionResult(content="resultado", is_error=False, status_code=200)


def make_tool(name: str = "get_order") -> Tool:
    return Tool(
        id="0192f0c0-0000-7000-8000-000000000030",
        kind=ToolKind.HTTP,
        name=name,
        description="Consulta pedido. Use quando o usuário citar número de pedido.",
        input_schema=SCHEMA,
        config={"method": "GET", "url_template": "https://api.x.com/o/{order_id}"},
    )


def test_builds_one_structured_tool_per_domain_tool():
    tools = build_structured_tools([make_tool("a"), make_tool("b")], StubDispatcher())
    assert [t.name for t in tools] == ["a", "b"]


def test_description_is_preserved_for_the_model():
    tool = build_structured_tools([make_tool()], StubDispatcher())[0]
    assert "número de pedido" in tool.description


def test_args_schema_reflects_input_schema():
    tool = build_structured_tools([make_tool()], StubDispatcher())[0]
    fields = tool.args_schema.model_fields
    assert set(fields) == {"order_id", "detalhado"}
    assert fields["order_id"].is_required() is True
    assert fields["detalhado"].is_required() is False


async def test_invocation_reaches_the_dispatcher():
    dispatcher = StubDispatcher()
    tool = build_structured_tools([make_tool()], dispatcher)[0]

    output = await tool.ainvoke({"order_id": "42"})

    assert output == "resultado"
    assert dispatcher.calls == [("get_order", {"order_id": "42"})]


async def test_tool_error_is_returned_as_text_not_raised():
    class FailingDispatcher:
        async def execute(self, tool, payload):
            return ExecutionResult(content="falhou feio", is_error=True, status_code=500)

    tool = build_structured_tools([make_tool()], FailingDispatcher())[0]

    output = await tool.ainvoke({"order_id": "42"})

    assert "falhou feio" in output


def test_cache_key_changes_with_updated_at():
    assert schema_cache_key("id-1", "2026-01-01") != schema_cache_key("id-1", "2026-01-02")
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_graph_tools.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/graph/tools.py
from __future__ import annotations

from functools import lru_cache
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, create_model

from enxame.domain.models import Tool

JSON_TO_PYTHON: dict[str, type] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def schema_cache_key(tool_id: str, updated_at: str) -> str:
    return f"{tool_id}:{updated_at}"


@lru_cache(maxsize=256)
def _cached_model(cache_key: str, schema_json: str) -> type[BaseModel]:
    import json

    return _build_model(json.loads(schema_json))


def _build_model(schema: dict[str, Any]) -> type[BaseModel]:
    properties: dict[str, Any] = schema.get("properties", {})
    required: set[str] = set(schema.get("required", []))
    fields: dict[str, Any] = {}

    for name, definition in properties.items():
        python_type = JSON_TO_PYTHON.get(definition.get("type", "string"), str)
        description = definition.get("description")
        if name in required:
            fields[name] = (python_type, Field(description=description))
        else:
            fields[name] = (python_type | None, Field(default=None, description=description))

    return create_model("ToolInput", **fields)


def args_model_for(tool: Tool, updated_at: str = "") -> type[BaseModel]:
    """Gera o modelo Pydantic a partir do JSON Schema, com cache por (id, updated_at)."""
    import json

    return _cached_model(
        schema_cache_key(tool.id, updated_at), json.dumps(tool.input_schema, sort_keys=True)
    )


def build_structured_tools(tools: list[Tool], dispatcher: Any) -> list[StructuredTool]:
    """Traduz ferramentas do domínio em ferramentas ligáveis ao chat model."""
    structured: list[StructuredTool] = []

    for tool in tools:

        def make_runner(bound_tool: Tool):
            async def run(**kwargs: Any) -> str:
                result = await dispatcher.execute(bound_tool, kwargs)
                return result.content

            return run

        structured.append(
            StructuredTool.from_function(
                coroutine=make_runner(tool),
                name=tool.name,
                description=tool.description,
                args_schema=args_model_for(tool),
            )
        )

    return structured
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_graph_tools.py -v`
Esperado: 7 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/graph/tools.py apps/api/tests/unit/test_graph_tools.py
git commit -m "feat: ferramentas dinâmicas a partir de JSON Schema"
```

---

## Task 10: Estado, fábrica de chat model e construção do grafo

> **Correções encontradas durante a implementação** (o código abaixo está desatualizado
> nestes pontos; o que está no repositório é a versão correta):
>
> 1. **`provider_params` precisa de uma allow-list, não de uma deny-list.** Passar
>    `max_tokens=16000` *ao lado* de `**agent.provider_params` é `TypeError` quando o
>    usuário informa `max_tokens`. Mas bloquear por nome (`model`, `api_key`) não basta:
>    o `ChatAnthropic` aceita cada campo por **dois nomes** — `api_key` é alias de
>    `anthropic_api_key`, e `populate_by_name=True` honra os dois — e `base_url` não
>    estava na lista. Redirecionar `base_url` não sobrescreve a chave: **entrega a chave
>    real do deployment para o dono do host**. Quatro bypasses confirmados
>    empiricamente. A correção é `ALLOWED_PROVIDER_PARAMS` (só os botões de tuning), com
>    recusa nomeando as chaves rejeitadas.
> 2. **O default de `recursion_limit` do langgraph não é 25.** Na versão instalada
>    (1.2.10) é `10007`, vindo de `LANGGRAPH_DEFAULT_RECURSION_LIMIT`. O risco real é o
>    inverso do imaginado: um contador que não avança faz ~5000 chamadas pagas antes de
>    parar. O grafo fixa `recursion_limit = 2 * max_iterations + 2` no `compile()`, que é
>    o único ponto que alcança produção — a Task 12 chama `astream` sem `config`.
> 3. **O `FakeChatModel` precisa devolver uma cópia da `AIMessage`.** O `add_messages`
>    carimba um id no objeto recebido e trata id repetido como *substituição*; devolver o
>    mesmo objeto duas vezes sobrescreve a mensagem anterior em vez de acrescentar, e o
>    loop de ferramenta termina cedo. Use `model_copy(deep=True, update={"id": None})`.
> 4. **Não sobrescrever o `tests/conftest.py`.** O Passo 4 da Task 11 propõe um arquivo
>    que apaga a fixture autouse `clear_settings_cache` — sem ela o `lru_cache` do
>    `get_settings` congela um `Settings` lido com o `.env` real e derruba
>    `monkeypatch.setenv` em todos os testes seguintes. Para o `tests.fakes` resolver,
>    use `pythonpath = ["src", "."]` no `pyproject.toml`, não `sys.path.insert`.

**Arquivos:**
- Criar: `apps/api/src/enxame/graph/state.py`
- Criar: `apps/api/src/enxame/adapters/chat_models.py`
- Criar: `apps/api/src/enxame/graph/builder.py`

- [ ] **Passo 1: Escrever o estado do grafo**

```python
# apps/api/src/enxame/graph/state.py
from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    iteration: int
```

- [ ] **Passo 2: Escrever a fábrica de chat model**

```python
# apps/api/src/enxame/adapters/chat_models.py
from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from enxame.config import get_settings
from enxame.domain.models import Agent


class UnsupportedProviderError(Exception):
    """Provedor não suportado nesta versão."""


def build_chat_model(agent: Agent) -> BaseChatModel:
    """Constrói o chat model do agente.

    `provider_params` é repassado como kwargs do construtor; o registro de
    capacidades por provedor e a validação na interface chegam na Fase 4.
    """
    settings = get_settings()

    if agent.provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=agent.model,
            max_tokens=16000,
            api_key=settings.anthropic_api_key.get_secret_value(),
            **agent.provider_params,
        )

    raise UnsupportedProviderError(f"provedor não suportado nesta versão: {agent.provider}")
```

- [ ] **Passo 3: Escrever o construtor do grafo**

```python
# apps/api/src/enxame/graph/builder.py
from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from enxame.domain.models import Agent
from enxame.graph.state import AgentState
from enxame.graph.tools import build_structured_tools


class IterationLimitExceeded(Exception):
    """O grafo atingiu o teto de iterações do agente."""


def build_graph(agent: Agent, chat_model: BaseChatModel, dispatcher: Any):
    """Compila o grafo do agente.

    Fase 1 implementa a topologia de nó único com ferramentas (§3.5.2 do spec).
    O nó `delegate` chega na Fase 5.
    """
    structured_tools = build_structured_tools(agent.tools, dispatcher)
    model = chat_model.bind_tools(structured_tools) if structured_tools else chat_model
    system = SystemMessage(content=agent.system_prompt())

    async def call_model(state: AgentState) -> dict[str, Any]:
        iteration = state["iteration"] + 1
        if iteration > agent.max_iterations:
            raise IterationLimitExceeded(
                f"teto de {agent.max_iterations} iterações atingido"
            )
        response = await model.ainvoke([system, *state["messages"]])
        return {"messages": [response], "iteration": iteration}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None):
            return "tools"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("model", call_model)
    graph.add_edge(START, "model")

    if structured_tools:
        graph.add_node("tools", ToolNode(structured_tools))
        graph.add_conditional_edges("model", route, {"tools": "tools", END: END})
        graph.add_edge("tools", "model")
    else:
        graph.add_edge("model", END)

    return graph.compile()
```

- [ ] **Passo 4: Verificar que os módulos importam**

Executar:
```bash
cd apps/api && uv run python -c "from enxame.graph.builder import build_graph; print('ok')"
```
Esperado: `ok`.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/graph/state.py apps/api/src/enxame/graph/builder.py \
        apps/api/src/enxame/adapters/chat_models.py
git commit -m "feat: estado, fábrica de chat model e construção do grafo"
```

---

## Task 11: Duplos de teste e testes do grafo

**Arquivos:**
- Criar: `apps/api/tests/fakes.py`
- Testar: `apps/api/tests/unit/test_graph_builder.py`

O `FakeChatModel` é escrito à mão, e não importado do `langchain_core`, para que o contrato de que dependemos seja explícito e não quebre com mudanças internas da biblioteca.

- [ ] **Passo 1: Escrever os duplos**

```python
# apps/api/tests/fakes.py
from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from enxame.domain.events import AgentEvent


class FakeChatModel(BaseChatModel):
    """Chat model com respostas roteirizadas.

    Devolve uma AIMessage por invocação, na ordem fornecida. `bind_tools` registra
    as ferramentas e devolve o próprio modelo, para que o grafo real seja exercitado.
    """

    responses: list[AIMessage]
    calls: list[list[BaseMessage]] = []
    bound_tools: list[Any] = []

    model_config = {"arbitrary_types_allowed": True}

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "FakeChatModel":
        self.bound_tools = list(tools)
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(list(messages))
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        return ChatResult(generations=[ChatGeneration(message=self.responses[index])])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._generate(messages, stop, None, **kwargs)


class FakeAgentRuntime:
    """Runtime que emite uma sequência fixa de AgentEvent, sem construir grafo."""

    def __init__(self, events: list[AgentEvent], final_output: str = "pronto") -> None:
        self._events = events
        self._final_output = final_output
        self.cancelled = False

    async def stream(self, agent: Any, user_input: str) -> AsyncIterator[AgentEvent]:
        for event in self._events:
            yield event

    async def cancel(self) -> None:
        self.cancelled = True

    @property
    def final_output(self) -> str:
        return self._final_output


class RaisingAgentRuntime:
    """Runtime que levanta uma exceção definida, para testar caminhos de falha."""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.final_output = ""

    async def stream(self, agent: Any, user_input: str) -> AsyncIterator[AgentEvent]:
        raise self._error
        yield  # pragma: no cover  torna a função um gerador assíncrono

    async def cancel(self) -> None:
        return None
```

- [ ] **Passo 2: Escrever os testes do grafo**

```python
# apps/api/tests/unit/test_graph_builder.py
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from enxame.adapters.http_tool import ExecutionResult
from enxame.domain.models import Agent, Tool, ToolKind
from enxame.graph.builder import IterationLimitExceeded, build_graph
from tests.fakes import FakeChatModel

SCHEMA = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}


class StubDispatcher:
    def __init__(self, content: str = "resultado", is_error: bool = False):
        self.content = content
        self.is_error = is_error
        self.calls = []

    async def execute(self, tool, payload):
        self.calls.append((tool.name, payload))
        return ExecutionResult(content=self.content, is_error=self.is_error, status_code=200)


def make_agent(with_tool: bool = True, max_iterations: int = 15) -> Agent:
    tools = []
    if with_tool:
        tools.append(
            Tool(
                id="0192f0c0-0000-7000-8000-000000000040",
                kind=ToolKind.HTTP,
                name="get_order",
                description="Consulta pedido",
                input_schema=SCHEMA,
                config={"method": "GET", "url_template": "https://api.x.com/o/{id}"},
            )
        )
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000041",
        name="agente",
        objective="Você ajuda com pedidos.",
        max_iterations=max_iterations,
        tools=tools,
    )


def tool_call_message(call_id: str = "call-1", args: dict | None = None) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": "get_order", "args": args or {"id": "42"}, "id": call_id, "type": "tool_call"}
        ],
    )


async def run(graph, text: str = "cadê meu pedido 42?"):
    return await graph.ainvoke({"messages": [HumanMessage(content=text)], "iteration": 0})


async def test_direct_answer_without_tools():
    model = FakeChatModel(responses=[AIMessage(content="Pedido entregue.")])
    graph = build_graph(make_agent(with_tool=False), model, StubDispatcher())

    state = await run(graph)

    assert state["messages"][-1].content == "Pedido entregue."
    assert state["iteration"] == 1


async def test_single_tool_call_then_answer():
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="Entregue ontem.")])
    dispatcher = StubDispatcher()
    graph = build_graph(make_agent(), model, dispatcher)

    state = await run(graph)

    assert dispatcher.calls == [("get_order", {"id": "42"})]
    assert state["messages"][-1].content == "Entregue ontem."
    assert state["iteration"] == 2


async def test_parallel_tool_calls_are_all_executed():
    parallel = AIMessage(
        content="",
        tool_calls=[
            {"name": "get_order", "args": {"id": "1"}, "id": "c1", "type": "tool_call"},
            {"name": "get_order", "args": {"id": "2"}, "id": "c2", "type": "tool_call"},
        ],
    )
    model = FakeChatModel(responses=[parallel, AIMessage(content="Ambos entregues.")])
    dispatcher = StubDispatcher()
    graph = build_graph(make_agent(), model, dispatcher)

    await run(graph)

    assert dispatcher.calls == [("get_order", {"id": "1"}), ("get_order", {"id": "2"})]


async def test_tool_error_is_delivered_to_the_model_and_run_continues():
    model = FakeChatModel(
        responses=[tool_call_message(), AIMessage(content="Não consegui consultar agora.")]
    )
    dispatcher = StubDispatcher(content="serviço indisponível", is_error=True)
    graph = build_graph(make_agent(), model, dispatcher)

    state = await run(graph)

    tool_messages = [m for m in state["messages"] if m.type == "tool"]
    assert "indisponível" in tool_messages[0].content
    assert state["messages"][-1].content == "Não consegui consultar agora."


async def test_iteration_limit_raises():
    """Um modelo que só pede ferramenta deve esbarrar no teto, não rodar para sempre."""
    model = FakeChatModel(responses=[tool_call_message()])
    graph = build_graph(make_agent(max_iterations=3), model, StubDispatcher())

    with pytest.raises(IterationLimitExceeded):
        await graph.ainvoke(
            {"messages": [HumanMessage(content="oi")], "iteration": 0},
            config={"recursion_limit": 50},
        )


async def test_system_prompt_is_sent_on_every_call():
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="fim")])
    graph = build_graph(make_agent(), model, StubDispatcher())

    await run(graph)

    for messages in model.calls:
        assert messages[0].type == "system"
        assert "pedidos" in messages[0].content
```

- [ ] **Passo 3: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_graph_builder.py -v`
Esperado: FAIL — `tests.fakes` ainda não está no path ou o grafo não compila.

- [ ] **Passo 4: Ajustar o `conftest.py` para expor o pacote de testes**

```python
# apps/api/tests/conftest.py
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
```

- [ ] **Passo 5: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_graph_builder.py -v`
Esperado: 6 passed.

- [ ] **Passo 6: Commit**

```bash
git add apps/api/tests/fakes.py apps/api/tests/unit/test_graph_builder.py apps/api/tests/conftest.py
git commit -m "test: duplos de teste e cobertura do grafo do agente"
```

---

## Task 12: Adapter AgentRuntime — tradução de eventos

> **Correções encontradas durante a implementação** (o código abaixo está desatualizado
> nestes pontos; o que está no repositório é a versão correta):
>
> 1. **`message.status == "error"` não detecta a falha que importa.** O runner do
>    `graph/tools.py` nunca levanta: devolve texto com `ERROR_PREFIX`, e o `ToolNode` só
>    carimba `status="error"` quando algo levantou. Confirmado rodando o grafo com
>    `StubDispatcher(is_error=True)`: chega `status=success` com
>    `'[tool error] ...'`. Como estava no rascunho, **toda ferramenta que falhou virava um
>    passo bem-sucedido** no histórico e na timeline. A condição correta é
>    `status == "error" or content.startswith(ERROR_PREFIX)` — e as duas metades disparam
>    em casos diferentes: o `status` é do `ToolNode` recusando a chamada sozinho (nome de
>    ferramenta que o modelo inventou, argumentos que falham a validação), o prefixo é o
>    formato de fio do executor. Um `Exception` genérico levantado dentro da ferramenta
>    **não** vira `ToolMessage` no langgraph 1.2.10: o handler default
>    (`_default_handle_tool_errors`) só converte `ToolInvocationError` e repropaga o resto,
>    derrubando o run. O `content` fica com o prefixo intacto: o passo registra o que o
>    modelo leu.
> 2. **`callable(getattr(message, "text", None))` é `True` e escolhe uma API depreciada.**
>    Em langchain-core 1.5.3 `AIMessage.text` é propriedade, mas devolve um `TextAccessor`
>    que ainda atende a uma chamada — o guard do rascunho pega esse ramo e emite
>    `LangChainDeprecationWarning` a cada mensagem. Use a propriedade. E converta com
>    `str()`: `TextAccessor` é subclasse de `str` **do langchain**, então ir direto para o
>    payload viola a invariante I2 sem quebrar `json.dumps`.
> 3. **`self._final_output` precisa ser zerado no início do `stream()`.** Um runtime
>    reutilizado cujo segundo run não produz texto reportaria a resposta do run anterior.
> 4. **`dispatcher` é `KindExecutor`, não `Any`** — é o protocolo que o resto da camada
>    de adapters já usa.
> 5. **O teste de vazamento precisa olhar o `payload`.** `type(event).__module__` não vê o
>    que está *dentro* do payload, que é o que vai para o Redis, para o SSE e para o banco.
>    O teste no repositório exige `json.dumps` e tipos builtin em qualquer profundidade.
> 6. **`return None` no `cancel()` quebra o lint.** Com docstring no corpo, o ruff 0.16
>    acusa `RET501`; o corpo fica só com a docstring.

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/langgraph_runtime.py`
- Testar: `apps/api/tests/unit/test_langgraph_runtime.py`

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_langgraph_runtime.py
from langchain_core.messages import AIMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.domain.events import StepType
from enxame.domain.models import Agent, Tool, ToolKind
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher

SCHEMA = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}


def make_agent() -> Agent:
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000050",
        name="agente",
        objective="Você ajuda com pedidos.",
        tools=[
            Tool(
                id="0192f0c0-0000-7000-8000-000000000051",
                kind=ToolKind.HTTP,
                name="get_order",
                description="Consulta pedido",
                input_schema=SCHEMA,
                config={"method": "GET", "url_template": "https://api.x.com/o/{id}"},
            )
        ],
    )


def tool_call_message() -> AIMessage:
    return AIMessage(
        content="Vou consultar.",
        tool_calls=[
            {"name": "get_order", "args": {"id": "42"}, "id": "call-1", "type": "tool_call"}
        ],
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )


async def collect(runtime, agent) -> list:
    return [event async for event in runtime.stream(agent, "cadê o pedido 42?")]


async def test_emits_text_tool_call_and_tool_result_in_order():
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="Entregue ontem.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    events = await collect(runtime, make_agent())

    types = [event.type for event in events]
    assert types == [
        StepType.TEXT,
        StepType.TOOL_CALL,
        StepType.TOOL_RESULT,
        StepType.TEXT,
    ]


async def test_tool_call_payload_carries_name_and_input():
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="fim")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    events = await collect(runtime, make_agent())
    call = next(e for e in events if e.type == StepType.TOOL_CALL)

    assert call.payload["tool_name"] == "get_order"
    assert call.payload["input"] == {"id": "42"}
    assert call.payload["tool_use_id"] == "call-1"


async def test_usage_is_carried_on_events():
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="fim")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    events = await collect(runtime, make_agent())

    assert events[0].usage.input_tokens == 100
    assert events[0].usage.output_tokens == 20


async def test_final_output_is_the_last_text():
    model = FakeChatModel(responses=[AIMessage(content="Resposta final.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    await collect(runtime, make_agent())

    assert runtime.final_output == "Resposta final."


async def test_no_langgraph_type_leaks_into_events():
    """Invariante I2: apenas tipos de domínio atravessam a fronteira."""
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="fim")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    events = await collect(runtime, make_agent())

    for event in events:
        assert type(event).__module__.startswith("enxame.domain")
        assert isinstance(event.payload, dict)
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_langgraph_runtime.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/adapters/langgraph_runtime.py
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from enxame.adapters.chat_models import build_chat_model
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent
from enxame.graph.builder import build_graph


def _usage_from(message: BaseMessage) -> Usage:
    metadata = getattr(message, "usage_metadata", None) or {}
    details = metadata.get("input_token_details") or {}
    return Usage(
        input_tokens=metadata.get("input_tokens", 0),
        output_tokens=metadata.get("output_tokens", 0),
        cache_read_tokens=details.get("cache_read", 0),
    )


class LangGraphRuntime:
    """Executa o grafo e traduz sua saída para eventos de domínio.

    É a única classe que conhece o formato do LangGraph do lado de fora de `graph/`.
    Nenhum tipo da biblioteca atravessa `stream()` (invariante I2).
    """

    def __init__(
        self,
        *,
        dispatcher: Any,
        chat_model: BaseChatModel | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._chat_model = chat_model
        self._final_output = ""

    @property
    def final_output(self) -> str:
        return self._final_output

    async def cancel(self) -> None:
        """Fase 1 não interrompe o grafo em andamento; a revogação é feita pelo Celery."""
        return None

    async def stream(self, agent: Agent, user_input: str) -> AsyncIterator[AgentEvent]:
        model = self._chat_model or build_chat_model(agent)
        graph = build_graph(agent, model, self._dispatcher)

        iteration = 0
        initial = {"messages": [HumanMessage(content=user_input)], "iteration": 0}

        async for chunk in graph.astream(initial, stream_mode="updates"):
            for node, update in chunk.items():
                if node == "model":
                    iteration = update.get("iteration", iteration)
                for message in update.get("messages", []):
                    for event in self._translate(message, iteration):
                        yield event

    def _translate(self, message: BaseMessage, iteration: int) -> list[AgentEvent]:
        if isinstance(message, AIMessage):
            return self._translate_ai(message, iteration)
        if isinstance(message, ToolMessage):
            return [
                AgentEvent(
                    type=StepType.TOOL_RESULT,
                    iteration=iteration,
                    payload={
                        "tool_use_id": message.tool_call_id,
                        "is_error": message.status == "error",
                        "content": str(message.content),
                    },
                )
            ]
        return []

    def _translate_ai(self, message: AIMessage, iteration: int) -> list[AgentEvent]:
        events: list[AgentEvent] = []
        usage = _usage_from(message)
        text = message.text() if callable(getattr(message, "text", None)) else message.content

        if text:
            self._final_output = str(text)
            events.append(
                AgentEvent(
                    type=StepType.TEXT,
                    iteration=iteration,
                    payload={"text": str(text)},
                    usage=usage,
                )
            )

        for call in message.tool_calls or []:
            events.append(
                AgentEvent(
                    type=StepType.TOOL_CALL,
                    iteration=iteration,
                    payload={
                        "tool_name": call["name"],
                        "tool_use_id": call["id"],
                        "input": call["args"],
                    },
                    usage=Usage() if events else usage,
                )
            )

        return events
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_langgraph_runtime.py -v`
Esperado: 5 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/adapters/langgraph_runtime.py \
        apps/api/tests/unit/test_langgraph_runtime.py
git commit -m "feat: adapter AgentRuntime com tradução para eventos de domínio"
```

---

## Task 13: Repositórios

> **Correções encontradas durante a implementação** (o código abaixo está desatualizado
> nestes pontos; o que está no repositório é a versão correta):
>
> 1. **`next_ordinal` desapareceu: o ordinal virou subconsulta do próprio INSERT.**
>    `add_step(run_id, event)` é uma única instrução — `coalesce(max(ordinal), 0) + 1`
>    correlacionado em `run_id`, com `RETURNING` da linha inteira. O rascunho gastava um
>    `SELECT` + um `INSERT` por evento, e um run emite um evento por resposta do modelo e
>    por resultado de ferramenta. **Isto não torna a numeração atômica:** dois escritores
>    em READ COMMITTED leem o mesmo máximo; quem rejeita o segundo é a
>    `uq_run_steps_ordinal`. Na Fase 1 uma única task Celery é dona do run, então não há
>    segundo escritor — a constraint é o que mantém a garantia se isso deixar de valer.
>    **O `DbRunStore` da Task 16 precisa acompanhar:** `add_step(rid, event)`, sem a
>    chamada a `next_ordinal`.
> 2. **`AgentRepository.create` quebrava com `tool_ids` repetidos.** `agent_tools` tem PK
>    composta `(agent_id, tool_id)` e a lista vem do corpo da requisição: `[x, x]` viola a
>    PK no flush, e a rota da Task 18 lê esse `IntegrityError` como colisão de nome e
>    responde "já existe agente com esse nome" — status errado e afirmação falsa sobre o
>    pedido. A de-duplicação preserva a ordem (`dict.fromkeys`, não `set`).
> 3. **`if agent_id:` virou `if agent_id is not None`.** Equivalente hoje — `uuid.UUID`
>    não define `__bool__` nem `__len__`, então até o UUID nulo é truthy — mas a
>    equivalência é acidental e some quando o tipo do parâmetro muda.
> 4. **A verificação por `import` não é verificação.** Foram escritos testes de unidade
>    para tudo o que não precisa de banco: `_to_tool`, `_to_agent` (inclusive o descarte
>    de ferramentas desabilitadas, que é o kill switch do operador) e a construção das
>    instruções, compiladas contra o dialeto postgresql. Os métodos que precisam de
>    `AsyncSession` ficam para a suíte de integração da Task 20, quando existir Postgres:
>    um duplo de sessão reportaria as garantias como cumpridas sem testar nenhuma.

**Arquivos:**
- Criar: `apps/api/src/enxame/db/repositories.py`
- Testar: `apps/api/tests/unit/test_repositories.py`

- [ ] **Passo 1: Implementar**

```python
# apps/api/src/enxame/db/repositories.py
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.models import AgentRow, AgentToolRow, RunRow, RunStepRow, ToolRow
from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, Tool, ToolKind


def _to_tool(row: ToolRow) -> Tool:
    return Tool(
        id=str(row.id),
        kind=ToolKind(row.kind),
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=row.config,
        enabled=row.enabled,
    )


def _to_agent(row: AgentRow) -> Agent:
    return Agent(
        id=str(row.id),
        name=row.name,
        objective=row.objective,
        guidance=row.guidance,
        provider=row.provider,
        model=row.model,
        provider_params=row.provider_params or {},
        max_iterations=row.max_iterations,
        status=row.status,
        paused_reason=row.paused_reason,
        tools=[_to_tool(t) for t in row.tools if t.enabled],
    )


class ToolRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self) -> list[ToolRow]:
        result = await self._session.execute(select(ToolRow).order_by(ToolRow.created_at.desc()))
        return list(result.scalars())

    async def get(self, tool_id: uuid.UUID) -> ToolRow | None:
        return await self._session.get(ToolRow, tool_id)

    async def create(self, **fields: Any) -> ToolRow:
        row = ToolRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: ToolRow) -> None:
        await self._session.delete(row)


class AgentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self) -> list[AgentRow]:
        result = await self._session.execute(select(AgentRow).order_by(AgentRow.created_at.desc()))
        return list(result.scalars())

    async def get_row(self, agent_id: uuid.UUID) -> AgentRow | None:
        return await self._session.get(AgentRow, agent_id)

    async def get_domain(self, agent_id: uuid.UUID) -> Agent | None:
        row = await self.get_row(agent_id)
        return _to_agent(row) if row else None

    async def create(self, tool_ids: list[uuid.UUID], **fields: Any) -> AgentRow:
        row = AgentRow(**fields)
        self._session.add(row)
        await self._session.flush()
        for tool_id in tool_ids:
            self._session.add(AgentToolRow(agent_id=row.id, tool_id=tool_id))
        await self._session.flush()
        await self._session.refresh(row)
        return row


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, agent_id: uuid.UUID, input_text: str) -> RunRow:
        row = RunRow(agent_id=agent_id, input=input_text, status="pending")
        self._session.add(row)
        await self._session.flush()
        return row

    async def get(self, run_id: uuid.UUID) -> RunRow | None:
        return await self._session.get(RunRow, run_id)

    async def list(self, agent_id: uuid.UUID | None = None) -> list[RunRow]:
        stmt = select(RunRow).order_by(RunRow.created_at.desc()).limit(50)
        if agent_id:
            stmt = stmt.where(RunRow.agent_id == agent_id)
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def mark_running(self, run: RunRow) -> None:
        run.status = "running"
        run.started_at = datetime.now(UTC)
        await self._session.flush()

    async def finish(
        self, run: RunRow, status: str, output: str | None = None, error: str | None = None
    ) -> None:
        run.status = status
        run.output = output
        run.error = error
        run.finished_at = datetime.now(UTC)
        await self._session.flush()

    async def accumulate_usage(self, run: RunRow, event: AgentEvent) -> None:
        run.input_tokens += event.usage.input_tokens
        run.output_tokens += event.usage.output_tokens
        run.cache_read_tokens += event.usage.cache_read_tokens
        run.iterations = max(run.iterations, event.iteration)
        await self._session.flush()

    async def next_ordinal(self, run_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(RunStepRow.ordinal)
            .where(RunStepRow.run_id == run_id)
            .order_by(RunStepRow.ordinal.desc())
            .limit(1)
        )
        last = result.scalar_one_or_none()
        return (last or 0) + 1

    async def add_step(self, run_id: uuid.UUID, ordinal: int, event: AgentEvent) -> RunStepRow:
        row = RunStepRow(
            run_id=run_id,
            ordinal=ordinal,
            iteration=event.iteration,
            type=str(event.type),
            payload=event.payload,
            duration_ms=event.duration_ms,
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def list_steps(self, run_id: uuid.UUID) -> list[RunStepRow]:
        result = await self._session.execute(
            select(RunStepRow).where(RunStepRow.run_id == run_id).order_by(RunStepRow.ordinal)
        )
        return list(result.scalars())
```

- [ ] **Passo 2: Verificar que o módulo importa**

Executar:
```bash
cd apps/api && uv run python -c "import enxame.db.repositories; print('ok')"
```
Esperado: `ok`.

- [ ] **Passo 3: Commit**

```bash
git add apps/api/src/enxame/db/repositories.py
git commit -m "feat: repositórios de ferramenta, agente e execução"
```

---

## Task 14: Executor de execução

**Arquivos:**
- Criar: `apps/api/src/enxame/services/run_executor.py`
- Testar: `apps/api/tests/unit/test_run_executor.py`

- [ ] **Passo 1: Escrever os testes que falham**

```python
# apps/api/tests/unit/test_run_executor.py
import pytest

from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent, RunStatus
from enxame.graph.builder import IterationLimitExceeded
from enxame.services.run_executor import RunExecutor
from tests.fakes import FakeAgentRuntime, RaisingAgentRuntime


class InMemoryRuns:
    """Substitui o repositório: guarda o que foi gravado, sem banco."""

    def __init__(self, agent: Agent):
        self.agent = agent
        self.status = RunStatus.PENDING
        self.output = None
        self.error = None
        self.steps: list[tuple[int, AgentEvent]] = []
        self.usage = Usage()

    async def load(self, run_id: str):
        return self.agent, "entrada do usuário"

    async def mark_running(self, run_id: str) -> None:
        self.status = RunStatus.RUNNING

    async def add_step(self, run_id: str, event: AgentEvent) -> None:
        self.steps.append((len(self.steps) + 1, event))

    async def accumulate_usage(self, run_id: str, event: AgentEvent) -> None:
        self.usage.input_tokens += event.usage.input_tokens
        self.usage.output_tokens += event.usage.output_tokens

    async def finish(self, run_id: str, status: RunStatus, output=None, error=None) -> None:
        self.status = status
        self.output = output
        self.error = error


class RecordingBus:
    def __init__(self):
        self.published: list[AgentEvent] = []

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        self.published.append(event)


def make_agent(status: str = "active") -> Agent:
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000060",
        name="agente",
        objective="objetivo",
        status=status,
    )


def sample_events() -> list[AgentEvent]:
    return [
        AgentEvent(
            type=StepType.TEXT,
            iteration=1,
            payload={"text": "pensando"},
            usage=Usage(input_tokens=10, output_tokens=5),
        ),
        AgentEvent(type=StepType.TOOL_CALL, iteration=1, payload={"tool_name": "t"}),
        AgentEvent(type=StepType.TOOL_RESULT, iteration=1, payload={"content": "ok"}),
    ]


async def test_persists_every_event_as_a_step_in_order():
    store = InMemoryRuns(make_agent())
    bus = RecordingBus()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert [ordinal for ordinal, _ in store.steps] == [1, 2, 3]
    assert [event.type for _, event in store.steps] == [
        StepType.TEXT,
        StepType.TOOL_CALL,
        StepType.TOOL_RESULT,
    ]


async def test_publishes_every_event_on_the_bus():
    store = InMemoryRuns(make_agent())
    bus = RecordingBus()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert len(bus.published) == 3


async def test_accumulates_usage():
    store = InMemoryRuns(make_agent())
    executor = RunExecutor(
        store=store, bus=RecordingBus(), runtime=FakeAgentRuntime(sample_events())
    )

    await executor.execute("run-1")

    assert store.usage.input_tokens == 10
    assert store.usage.output_tokens == 5


async def test_finishes_succeeded_with_final_output():
    store = InMemoryRuns(make_agent())
    executor = RunExecutor(
        store=store,
        bus=RecordingBus(),
        runtime=FakeAgentRuntime(sample_events(), final_output="Resposta."),
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.SUCCEEDED
    assert store.output == "Resposta."


async def test_paused_agent_is_refused_without_running():
    store = InMemoryRuns(make_agent(status="paused"))
    executor = RunExecutor(store=store, bus=RecordingBus(), runtime=FakeAgentRuntime([]))

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error == "agent_paused"
    assert store.steps == []


async def test_iteration_limit_finishes_as_exhausted_not_failed():
    store = InMemoryRuns(make_agent())
    executor = RunExecutor(
        store=store,
        bus=RecordingBus(),
        runtime=RaisingAgentRuntime(IterationLimitExceeded("teto")),
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.EXHAUSTED


async def test_unexpected_error_still_writes_terminal_state():
    """Invariante I3: nenhuma execução permanece em running."""
    store = InMemoryRuns(make_agent())
    executor = RunExecutor(
        store=store, bus=RecordingBus(), runtime=RaisingAgentRuntime(RuntimeError("explodiu"))
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert "explodiu" in store.error
```

- [ ] **Passo 2: Rodar os testes e confirmar que falham**

Executar: `cd apps/api && uv run pytest tests/unit/test_run_executor.py -v`
Esperado: FAIL com `ModuleNotFoundError`.

- [ ] **Passo 3: Implementar**

```python
# apps/api/src/enxame/services/run_executor.py
from __future__ import annotations

from typing import Any, Protocol

import structlog

from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, RunStatus
from enxame.graph.builder import IterationLimitExceeded

logger = structlog.get_logger(__name__)


class RunStore(Protocol):
    async def load(self, run_id: str) -> tuple[Agent, str]: ...
    async def mark_running(self, run_id: str) -> None: ...
    async def add_step(self, run_id: str, event: AgentEvent) -> None: ...
    async def accumulate_usage(self, run_id: str, event: AgentEvent) -> None: ...
    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None: ...


class RunExecutor:
    """Orquestra uma execução: prepara, consome o stream do runtime e finaliza.

    O loop de tool-calling vive no grafo; aqui trata-se apenas de traduzir para
    persistência e publicação, e de garantir estado terminal (invariante I3).
    """

    def __init__(self, *, store: RunStore, bus: Any, runtime: Any) -> None:
        self._store = store
        self._bus = bus
        self._runtime = runtime

    async def execute(self, run_id: str) -> None:
        agent, user_input = await self._store.load(run_id)

        if agent.status == "paused":
            await self._store.finish(run_id, RunStatus.FAILED, error="agent_paused")
            return

        await self._store.mark_running(run_id)

        status = RunStatus.SUCCEEDED
        output: str | None = None
        error: str | None = None

        try:
            async for event in self._runtime.stream(agent, user_input):
                await self._store.add_step(run_id, event)
                await self._bus.publish(run_id, event)
                await self._store.accumulate_usage(run_id, event)
            output = self._runtime.final_output
        except IterationLimitExceeded:
            status = RunStatus.EXHAUSTED
            logger.warning("run.exhausted", run_id=run_id, agent_id=agent.id)
        except Exception as exc:  # noqa: BLE001  estado terminal é obrigatório
            status = RunStatus.FAILED
            error = str(exc)
            logger.exception("run.failed", run_id=run_id, agent_id=agent.id)
        finally:
            await self._store.finish(run_id, status, output=output, error=error)
```

- [ ] **Passo 4: Rodar os testes e confirmar que passam**

Executar: `cd apps/api && uv run pytest tests/unit/test_run_executor.py -v`
Esperado: 7 passed.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/services/run_executor.py apps/api/tests/unit/test_run_executor.py
git commit -m "feat: executor de execução com estado terminal garantido"
```

---

## Task 15: Barramento de eventos em Redis

**Arquivos:**
- Criar: `apps/api/src/enxame/adapters/redis_bus.py`
- Testar: `apps/api/tests/integration/test_redis_bus.py`

- [ ] **Passo 1: Escrever o teste de integração que falha**

```python
# apps/api/tests/integration/test_redis_bus.py
import asyncio

import pytest

from enxame.adapters.redis_bus import RedisEventBus
from enxame.domain.events import AgentEvent, StepType

pytestmark = pytest.mark.integration


async def test_published_event_reaches_subscriber():
    bus = RedisEventBus()
    run_id = "run-teste-1"
    received: list[AgentEvent] = []

    async def consume():
        async for event in bus.subscribe(run_id):
            received.append(event)
            break

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.2)  # deixa a assinatura se estabelecer

    await bus.publish(
        run_id, AgentEvent(type=StepType.TEXT, iteration=1, payload={"text": "olá"})
    )
    await asyncio.wait_for(task, timeout=5)

    assert received[0].payload["text"] == "olá"
    await bus.close()
```

- [ ] **Passo 2: Marcar a suíte de integração no `pyproject.toml`**

Acrescentar em `[tool.pytest.ini_options]`:

```toml
markers = ["integration: exige Postgres e Redis em execução"]
```

- [ ] **Passo 3: Rodar o teste e confirmar que falha**

Executar: `cd apps/api && uv run pytest tests/integration/test_redis_bus.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'enxame.adapters.redis_bus'`.

- [ ] **Passo 4: Implementar**

```python
# apps/api/src/enxame/adapters/redis_bus.py
from __future__ import annotations

from collections.abc import AsyncIterator

import redis.asyncio as redis

from enxame.config import get_settings
from enxame.domain.events import AgentEvent


def channel_for(run_id: str) -> str:
    return f"run:{run_id}:events"


class RedisEventBus:
    """Publica eventos de execução e permite que o SSE os retransmita.

    O pub/sub carrega apenas o fluxo ao vivo; o histórico vem do banco (§6.2 do spec),
    de modo que um cliente que conecta tarde não perde passos.
    """

    def __init__(self, url: str | None = None) -> None:
        self._client = redis.from_url(url or get_settings().redis_url, decode_responses=True)

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        await self._client.publish(channel_for(run_id), event.model_dump_json())

    async def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]:
        pubsub = self._client.pubsub()
        await pubsub.subscribe(channel_for(run_id))
        try:
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                yield AgentEvent.model_validate_json(message["data"])
        finally:
            await pubsub.unsubscribe(channel_for(run_id))
            await pubsub.aclose()

    async def close(self) -> None:
        await self._client.aclose()
```

- [ ] **Passo 5: Rodar o teste com Redis disponível e confirmar que passa**

Executar:
```bash
docker run -d --rm --name enxame-redis-test -p 6379:6379 redis:7
cd apps/api && REDIS_URL=redis://localhost:6379/0 ANTHROPIC_API_KEY=x \
  DATABASE_URL=postgresql+asyncpg://u:p@localhost/x \
  uv run pytest tests/integration/test_redis_bus.py -v
docker stop enxame-redis-test
```
Esperado: 1 passed.

- [ ] **Passo 6: Commit**

```bash
git add apps/api/src/enxame/adapters/redis_bus.py apps/api/tests/integration/test_redis_bus.py \
        apps/api/pyproject.toml
git commit -m "feat: barramento de eventos de execução em Redis"
```

---

## Task 16: Celery e a task de execução

> **Defeitos encontrados antes de implementar** (achados durante as Tasks 13 e 14; o
> rascunho abaixo ainda os contém):
>
> 1. **`DbRunStore.finish` falha exatamente no caminho pelo qual existe.** Ela escreve
>    pela mesma `AsyncSession` em que a execução acabou de estourar. Depois de um erro de
>    banco o PostgreSQL aborta a transação, e a escrita do `finally` levanta
>    `PendingRollbackError` — deixando o run em `running`, que é a violação do invariante
>    I3 que o `finally` deveria impedir. Precisa de `await self._session.rollback()` antes
>    de tocar na linha.
> 2. **`mark_running`, `accumulate_usage` e `finish` desreferenciam `None`.** As três
>    fazem `run = await self._runs.get(uuid.UUID(run_id))` e passam o resultado direto
>    para um método anotado `run: RunRow`; `get` devolve `RunRow | None`. O `load` levanta
>    `LookupError` limpo — as outras três levantariam `AttributeError` dentro da task.
> 3. **O tratamento de `SoftTimeLimitExceeded` é código morto.** A exceção herda de
>    `Exception` (MRO verificado: `SoftTimeLimitExceeded → Exception → BaseException`), e
>    o `except Exception` do `RunExecutor` a captura primeiro. O `except` externo em
>    `execute_run` nunca dispara: `_mark_timeout` nunca roda e o código de erro
>    `soft_time_limit_exceeded` nunca aparece em linha nenhuma. O I3 continua intacto (o
>    run termina `failed` com a mensagem da exceção); o que não existe é o código de erro
>    prometido. Ou remover o handler externo, ou capturar antes do handler amplo.
> 4. **`add_step` perdeu o `next_ordinal`** (ver correção 1 da Task 13): a assinatura é
>    `await self._runs.add_step(rid, event)`, uma instrução só.
> 5. **`load` levanta `LookupError` em português** e roda antes do `try`, então um run cujo
>    agente sumiu fica em `pending` para sempre. Não viola o I3 (`pending` não é
>    `running`), mas nada o termina. Mensagens em inglês, conforme o CLAUDE.md.

**Arquivos:**
- Criar: `apps/api/src/enxame/tasks/celery_app.py`
- Criar: `apps/api/src/enxame/tasks/runs.py`
- Criar: `apps/api/src/enxame/services/db_run_store.py`

- [ ] **Passo 1: Implementar o `RunStore` sobre o banco**

```python
# apps/api/src/enxame/services/db_run_store.py
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.repositories import AgentRepository, RunRepository, _to_agent
from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, RunStatus


class DbRunStore:
    """Implementação do protocolo RunStore sobre SQLAlchemy."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._runs = RunRepository(session)
        self._agents = AgentRepository(session)

    async def load(self, run_id: str) -> tuple[Agent, str]:
        run = await self._runs.get(uuid.UUID(run_id))
        if run is None:
            raise LookupError(f"execução não encontrada: {run_id}")
        agent_row = await self._agents.get_row(run.agent_id)
        if agent_row is None:
            raise LookupError(f"agente não encontrado: {run.agent_id}")
        return _to_agent(agent_row), run.input

    async def mark_running(self, run_id: str) -> None:
        run = await self._runs.get(uuid.UUID(run_id))
        await self._runs.mark_running(run)
        await self._session.commit()

    async def add_step(self, run_id: str, event: AgentEvent) -> None:
        rid = uuid.UUID(run_id)
        ordinal = await self._runs.next_ordinal(rid)
        await self._runs.add_step(rid, ordinal, event)
        await self._session.commit()

    async def accumulate_usage(self, run_id: str, event: AgentEvent) -> None:
        run = await self._runs.get(uuid.UUID(run_id))
        await self._runs.accumulate_usage(run, event)
        await self._session.commit()

    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None:
        run = await self._runs.get(uuid.UUID(run_id))
        await self._runs.finish(run, str(status), output=output, error=error)
        await self._session.commit()
```

- [ ] **Passo 2: Implementar a aplicação Celery**

```python
# apps/api/src/enxame/tasks/celery_app.py
from celery import Celery

from enxame.config import get_settings

settings = get_settings()

celery_app = Celery("enxame", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_soft_time_limit=settings.run_soft_time_limit,
    task_time_limit=settings.run_soft_time_limit + 60,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)
celery_app.autodiscover_tasks(["enxame.tasks"])
```

- [ ] **Passo 3: Implementar a task**

```python
# apps/api/src/enxame/tasks/runs.py
from __future__ import annotations

import asyncio

import structlog
from celery.exceptions import SoftTimeLimitExceeded

from enxame.adapters.http_tool import HttpToolExecutor
from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.adapters.redis_bus import RedisEventBus
from enxame.adapters.tool_dispatch import ToolDispatcher
from enxame.db.base import get_session_factory
from enxame.domain.models import RunStatus, ToolKind
from enxame.services.db_run_store import DbRunStore
from enxame.services.run_executor import RunExecutor
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)


async def _run(run_id: str) -> None:
    bus = RedisEventBus()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: HttpToolExecutor()})
    try:
        async with get_session_factory()() as session:
            store = DbRunStore(session)
            executor = RunExecutor(
                store=store, bus=bus, runtime=LangGraphRuntime(dispatcher=dispatcher)
            )
            await executor.execute(run_id)
    finally:
        await bus.close()


async def _mark_timeout(run_id: str) -> None:
    async with get_session_factory()() as session:
        await DbRunStore(session).finish(
            run_id, RunStatus.FAILED, error="soft_time_limit_exceeded"
        )


@celery_app.task(
    name="enxame.execute_run",
    autoretry_for=(ConnectionError,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def execute_run(run_id: str) -> None:
    logger.info("run.started", run_id=run_id)
    try:
        asyncio.run(_run(run_id))
    except SoftTimeLimitExceeded:
        logger.warning("run.soft_time_limit", run_id=run_id)
        asyncio.run(_mark_timeout(run_id))
```

- [ ] **Passo 4: Verificar que a task é registrada**

Executar:
```bash
cd apps/api && ANTHROPIC_API_KEY=x DATABASE_URL=postgresql+asyncpg://u:p@localhost/x \
  REDIS_URL=redis://localhost:6379/0 \
  uv run python -c "from enxame.tasks.runs import execute_run; print(execute_run.name)"
```
Esperado: `enxame.execute_run`.

- [ ] **Passo 5: Commit**

```bash
git add apps/api/src/enxame/tasks apps/api/src/enxame/services/db_run_store.py
git commit -m "feat: Celery e task de execução com tratamento de soft time limit"
```

---

## Task 17: API — aplicação e rotas de ferramenta

**Arquivos:**
- Criar: `apps/api/src/enxame/api/main.py`
- Criar: `apps/api/src/enxame/api/deps.py`
- Criar: `apps/api/src/enxame/api/schemas.py`
- Criar: `apps/api/src/enxame/api/routes/tools.py`
- Testar: `apps/api/tests/integration/test_api_tools.py`

- [ ] **Passo 1: Escrever o teste de integração que falha**

```python
# apps/api/tests/integration/test_api_tools.py
import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app

pytestmark = pytest.mark.integration

PAYLOAD = {
    "kind": "http",
    "name": "get_order",
    "description": "Consulta pedido. Use quando o usuário citar número de pedido.",
    "input_schema": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    },
    "config": {"method": "GET", "url_template": "https://api.exemplo.com/o/{order_id}"},
}


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def test_create_then_list_tool():
    async with await client() as http:
        created = await http.post("/api/v1/tools", json=PAYLOAD)
        assert created.status_code == 201
        assert created.json()["name"] == "get_order"

        listed = await http.get("/api/v1/tools")
        assert any(t["name"] == "get_order" for t in listed.json()["items"])


async def test_rejects_non_https_url():
    async with await client() as http:
        bad = {**PAYLOAD, "name": "inseguro", "config": {**PAYLOAD["config"],
               "url_template": "http://api.exemplo.com/x"}}
        response = await http.post("/api/v1/tools", json=bad)
        assert response.status_code == 422


async def test_rejects_input_schema_that_is_not_object():
    async with await client() as http:
        bad = {**PAYLOAD, "name": "schema_ruim", "input_schema": {"type": "string"}}
        response = await http.post("/api/v1/tools", json=bad)
        assert response.status_code == 422


async def test_health_reports_dependencies():
    async with await client() as http:
        response = await http.get("/health")
        assert response.status_code == 200
        assert response.json()["postgres"] is True
        assert response.json()["redis"] is True
```

- [ ] **Passo 2: Rodar o teste e confirmar que falha**

Executar: `cd apps/api && uv run pytest tests/integration/test_api_tools.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'enxame.api.main'`.

- [ ] **Passo 3: Implementar os schemas**

```python
# apps/api/src/enxame/api/schemas.py
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from enxame.domain.models import CONFIG_BY_KIND, ToolKind


class ToolCreate(BaseModel):
    kind: ToolKind
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    def validated_config(self) -> dict[str, Any]:
        model = CONFIG_BY_KIND.get(self.kind)
        if model is None:
            raise ValueError(f"kind não suportado nesta versão: {self.kind}")
        return model.model_validate(self.config).model_dump(mode="json")


class ToolOut(BaseModel):
    id: str
    kind: str
    name: str
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool
    created_at: datetime


class ToolList(BaseModel):
    items: list[ToolOut]


class ToolTestRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class ToolTestResponse(BaseModel):
    content: str
    is_error: bool
    status_code: int | None = None


class AgentCreate(BaseModel):
    name: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    guidance: str | None = None
    provider: str = "anthropic"
    model: str = "claude-opus-5"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = Field(default=15, ge=1, le=50)
    tool_ids: list[str] = Field(default_factory=list)


class AgentOut(BaseModel):
    id: str
    name: str
    objective: str
    guidance: str | None
    provider: str
    model: str
    max_iterations: int
    status: str
    tool_ids: list[str]
    created_at: datetime


class AgentList(BaseModel):
    items: list[AgentOut]


class RunCreate(BaseModel):
    input: str = Field(min_length=1)


class RunStepOut(BaseModel):
    ordinal: int
    iteration: int
    type: str
    payload: dict[str, Any]
    duration_ms: int | None


class RunOut(BaseModel):
    id: str
    agent_id: str
    status: str
    input: str
    output: str | None
    error: str | None
    iterations: int
    input_tokens: int
    output_tokens: int
    created_at: datetime
    steps: list[RunStepOut] = Field(default_factory=list)


class RunList(BaseModel):
    items: list[RunOut]
```

- [ ] **Passo 4: Implementar as dependências**

```python
# apps/api/src/enxame/api/deps.py
from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.redis_bus import RedisEventBus
from enxame.db.base import get_session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session


async def get_bus() -> AsyncIterator[RedisEventBus]:
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()
```

- [ ] **Passo 5: Implementar as rotas de ferramenta**

```python
# apps/api/src/enxame/api/routes/tools.py
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.http_tool import HttpToolExecutor
from enxame.adapters.tool_dispatch import ToolDispatcher
from enxame.api.deps import get_session
from enxame.api.schemas import ToolCreate, ToolList, ToolOut, ToolTestRequest, ToolTestResponse
from enxame.db.repositories import ToolRepository, _to_tool
from enxame.domain.models import ToolKind

router = APIRouter(prefix="/tools", tags=["tools"])


def _out(row) -> ToolOut:
    return ToolOut(
        id=str(row.id),
        kind=row.kind,
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=row.config,
        enabled=row.enabled,
        created_at=row.created_at,
    )


@router.get("", response_model=ToolList)
async def list_tools(session: AsyncSession = Depends(get_session)) -> ToolList:
    rows = await ToolRepository(session).list()
    return ToolList(items=[_out(row) for row in rows])


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(
    payload: ToolCreate, session: AsyncSession = Depends(get_session)
) -> ToolOut:
    try:
        config = payload.validated_config()
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    if payload.input_schema.get("type") != "object" or "properties" not in payload.input_schema:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="input_schema deve ser type: object e declarar properties",
        )

    try:
        row = await ToolRepository(session).create(
            kind=str(payload.kind),
            name=payload.name,
            description=payload.description,
            input_schema=payload.input_schema,
            config=config,
            enabled=payload.enabled,
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="já existe ferramenta com esse nome") from exc

    return _out(row)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(tool_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> None:
    repo = ToolRepository(session)
    row = await repo.get(tool_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ferramenta não encontrada")
    try:
        await repo.delete(row)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="ferramenta em uso por um agente"
        ) from exc


@router.post("/{tool_id}/test", response_model=ToolTestResponse)
async def test_tool(
    tool_id: uuid.UUID,
    payload: ToolTestRequest,
    session: AsyncSession = Depends(get_session),
) -> ToolTestResponse:
    """Executa a ferramenta isoladamente. É o caminho principal de depuração de cadastro."""
    row = await ToolRepository(session).get(tool_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ferramenta não encontrada")

    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: HttpToolExecutor()})
    result = await dispatcher.execute(_to_tool(row), payload.input)
    return ToolTestResponse(
        content=result.content, is_error=result.is_error, status_code=result.status_code
    )
```

- [ ] **Passo 6: Implementar a aplicação**

```python
# apps/api/src/enxame/api/main.py
from __future__ import annotations

import logging

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.routes import agents, runs, tools
from enxame.config import get_settings
from enxame.db.base import get_engine


def configure_logging() -> None:
    logging.basicConfig(level=get_settings().log_level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="enxame", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(tools.router, prefix="/api/v1")
    app.include_router(agents.router, prefix="/api/v1")
    app.include_router(runs.router, prefix="/api/v1")

    @app.get("/health")
    async def health() -> dict[str, bool]:
        postgres = False
        redis_ok = False
        try:
            async with get_engine().connect() as connection:
                await connection.execute(text("SELECT 1"))
            postgres = True
        except Exception:  # noqa: BLE001
            postgres = False
        bus = RedisEventBus()
        try:
            await bus._client.ping()
            redis_ok = True
        except Exception:  # noqa: BLE001
            redis_ok = False
        finally:
            await bus.close()
        return {"postgres": postgres, "redis": redis_ok}

    return app


app = create_app()
```

> **Ordem de importação.** `main.py` importa `routes.agents` e `routes.runs`, criados nas Tasks 18 e 19. Até lá, importar `enxame.api.main` levanta `ModuleNotFoundError` — o esperado. A aplicação só se torna importável ao fim da Task 19, e é lá que a verificação acontece.

- [ ] **Passo 7: Commit (a verificação ocorre ao fim da Task 19)**

```bash
git add apps/api/src/enxame/api apps/api/tests/integration/test_api_tools.py
git commit -m "feat: aplicação FastAPI e rotas de ferramenta"
```

---

## Task 18: API — rotas de agente

> **Defeitos e mudanças mecânicas** (achados durante a Task 17):
>
> 1. **Ligar o router no `main.py`:** acrescentar `agents` ao `from enxame.api.routes
>    import ...` e uma linha `app.include_router(agents.router, prefix=API_PREFIX)` — há um
>    comentário marcando o lugar. O `main.py` da Task 17 só monta os routers que existiam
>    naquele momento, justamente para a aplicação ser importável e testável desde já.
> 2. **Não escrever `session: AsyncSession = Depends(get_session)`.** O `B008` do ruff está
>    ligado neste repo e rejeita chamada de função em argumento default. Usar `SessionDep`,
>    exportado por `enxame.api.deps`.
> 3. **`_to_agent` agora é `to_agent`** (público): era um nome privado importado de dois
>    outros pacotes.
> 4. **Um `tool_id` malformado vira 500.** `tool_ids=[uuid.UUID(tid) for tid in
>    payload.tool_ids]` está *dentro* do `try` que só captura `IntegrityError`; um UUID
>    inválido levanta `ValueError`. Corrigir no modelo — `tool_ids: list[uuid.UUID]` — para
>    virar 422 nomeando o campo.
> 5. **Um `tool_id` inexistente é reportado como colisão de nome.** `agent_tools.tool_id` é
>    FK para `tools.id`; um corpo citando ferramenta que não existe levanta `IntegrityError`
>    no flush, e o handler responde "já existe agente com esse nome" — afirmação falsa e
>    status errado. Caso diferente do id repetido, que o `_agent_tool_links` já trata. Ou
>    conferir os ids antes de inserir, ou distinguir a constraint.
> 6. Todas as mensagens `detail=` em inglês.

> **Notas da Task 16:**
>
> 1. **`RunRepository.mark_running` não existe mais.** Virou `claim(run_id) -> bool`, um
>    `UPDATE ... WHERE id = :id AND status = 'pending'` cujo número de linhas afetadas diz
>    qual entrega é dona do run — a defesa contra a reentrega do Celery reexecutar um run
>    pela metade. Quem começa um run é o worker, não a rota.
> 2. **`execute_run.delay(...)` tem que vir depois do `commit`**, como no rascunho: o
>    worker pode reivindicar o run antes de a transação da rota fechar, e aí `load`
>    levanta `LookupError` num run que existe.
> 3. ~~Importar `enxame.tasks.runs` exige ambiente completo.~~ **Isto é falso** — foi
>    verificado na Task 18 e não se sustenta. `@celery_app.task` sobre uma app não
>    finalizada devolve um `PromiseProxy`, e o import não resolve nada: sem
>    `ANTHROPIC_API_KEY`, `DATABASE_URL` nem `REDIS_URL`, `from enxame.tasks.runs import
>    execute_run` funciona; quem levanta `ValidationError` é o primeiro atributo tocado
>    (`.name`, `.delay`), já em processo que tem as variáveis.
>
>    A razão **verdadeira** para importar `execute_run` preguiçosamente numa rota é outra:
>    `enxame.tasks.runs` é a raiz de composição do worker, então importá-lo no topo traz
>    LangGraph, o barramento Redis e o executor HTTP para dentro do processo web — e uma
>    instalação quebrada de qualquer um deles derrubaria o `/health`, justamente o endpoint
>    que existe para dizer o que está quebrado.

**Arquivos:**
- Criar: `apps/api/src/enxame/api/routes/agents.py`

- [ ] **Passo 1: Implementar**

```python
# apps/api/src/enxame/api/routes/agents.py
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.api.deps import get_session
from enxame.api.schemas import AgentCreate, AgentList, AgentOut, RunCreate, RunOut
from enxame.db.repositories import AgentRepository, RunRepository
from enxame.tasks.runs import execute_run

router = APIRouter(prefix="/agents", tags=["agents"])


def _out(row) -> AgentOut:
    return AgentOut(
        id=str(row.id),
        name=row.name,
        objective=row.objective,
        guidance=row.guidance,
        provider=row.provider,
        model=row.model,
        max_iterations=row.max_iterations,
        status=row.status,
        tool_ids=[str(tool.id) for tool in row.tools],
        created_at=row.created_at,
    )


@router.get("", response_model=AgentList)
async def list_agents(session: AsyncSession = Depends(get_session)) -> AgentList:
    rows = await AgentRepository(session).list()
    return AgentList(items=[_out(row) for row in rows])


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentCreate, session: AsyncSession = Depends(get_session)
) -> AgentOut:
    try:
        row = await AgentRepository(session).create(
            tool_ids=[uuid.UUID(tid) for tid in payload.tool_ids],
            name=payload.name,
            objective=payload.objective,
            guidance=payload.guidance,
            provider=payload.provider,
            model=payload.model,
            provider_params=payload.provider_params,
            max_iterations=payload.max_iterations,
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="já existe agente com esse nome"
        ) from exc
    return _out(row)


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> AgentOut:
    row = await AgentRepository(session).get_row(agent_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="agente não encontrado")
    return _out(row)


@router.post("/{agent_id}/run", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def run_agent(
    agent_id: uuid.UUID, payload: RunCreate, session: AsyncSession = Depends(get_session)
) -> RunOut:
    agent = await AgentRepository(session).get_row(agent_id)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="agente não encontrado")
    if agent.status == "paused":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="agent_paused")

    run = await RunRepository(session).create(agent_id, payload.input)
    await session.commit()

    execute_run.delay(str(run.id))

    return RunOut(
        id=str(run.id),
        agent_id=str(run.agent_id),
        status=run.status,
        input=run.input,
        output=None,
        error=None,
        iterations=0,
        input_tokens=0,
        output_tokens=0,
        created_at=run.created_at,
    )
```

- [ ] **Passo 2: Commit**

```bash
git add apps/api/src/enxame/api/routes/agents.py
git commit -m "feat: rotas de agente com disparo manual de execução"
```

---

## Task 19: API — rotas de execução e stream SSE

> **Defeitos encontrados antes de implementar** (achados durante a Task 15; o rascunho
> abaixo ainda os contém, e dois deles penduram o cliente para sempre):
>
> 1. **A API do barramento mudou: `subscribe()` não existe mais.** Agora é
>    `async with bus.subscription(run_id) as stream:`, e a assinatura só está viva quando
>    o `__aenter__` retorna — o `await pubsub.subscribe()` do redis-py retorna quando o
>    comando foi *escrito no socket*, não quando o servidor registrou o canal (o próprio
>    fonte comenta: *"don't parse the response in this function — it could pull a
>    legitimate message off the stack"*, `redis/asyncio/client.py:919`). O barramento agora
>    segura o frame de confirmação `{"type": "subscribe"}` antes de liberar o stream.
> 2. **A assinatura precisa abrir ANTES do `list_steps`.** Do jeito do rascunho —
>    histórico, depois assinatura — todo evento publicado no intervalo se perde, porque
>    pub/sub não tem buffer nem replay. E se o run terminar nesse intervalo, nenhum evento
>    novo será publicado, o laço nunca acorda e o cliente **nunca recebe `done`**.
> 3. **Inverter a ordem não basta: o estado terminal não é publicado no barramento.** O
>    `RunExecutor` publica os eventos do runtime e depois escreve o estado final via
>    `store.finish` — sem frame nenhum. Então mesmo com a assinatura viva antes do
>    histórico, um run que termina em silêncio deixa o cliente bloqueado num evento que
>    nunca virá. Por isso existe `stream.next_event(timeout=...)`: **a checagem de estado
>    terminal tem que rodar no tick do timeout, não só depois de um evento.** A alternativa
>    mais limpa — o executor publicar um frame terminal — mexe no executor e no
>    `AgentEvent`, e ficou por decidir.
> 4. **Assinar antes troca perda de evento por entrega duplicada.** Um passo gravado antes
>    do `list_steps` e publicado depois da assinatura viva chega duas vezes. O publisher
>    precisa de chave de deduplicação.
> 5. **`ordinal = len(await repo.list_steps(run_id))` é um palpite do cliente.** O ordinal
>    real é `max(ordinal) + 1` calculado dentro do INSERT (Task 13); uma contagem diverge
>    permanentemente do máximo depois de qualquer buraco — um insert rejeitado pela
>    `uq_run_steps_ordinal`, uma linha apagada. E agora que os fluxos vivo e armazenado se
>    sobrepõem, esse número inventado é justamente a chave de dedup que falta.
>    **Correção recomendada:** o executor publica o ordinal que o INSERT devolveu — o
>    `RunRepository.add_step` já retorna a linha, quem descarta é o protocolo `RunStore`.
> 6. **O stream segura uma conexão do Postgres e uma transação aberta pelo run inteiro.**
>    `stream_run` recebe a `session` da requisição e continua consultando (`repo.get` +
>    `session.refresh`) enquanto durar o run: um espectador de um run de 10 minutos prende
>    uma conexão do pool e uma transação ociosa por 10 minutos, atrapalhando o VACUUM. Pior,
>    a re-checagem depende de READ COMMITTED tirar snapshot novo por statement — sob
>    REPEATABLE READ o status nunca pareceria mudar e o laço nunca sairia. Usar sessão
>    curta por checagem, não a da requisição.
> 7. **`detail="execução não encontrada"` está em português**, em `get_run` e em
>    `stream_run`. Mensagens de erro em inglês, conforme o CLAUDE.md.
>
> **Acrescentado durante a Task 17:**
>
> 8. **Ligar o router no `main.py`** (`runs` no import + um `include_router`), e usar
>    `SessionDep` e `BusDep` de `enxame.api.deps` em vez de `Depends(...)` em argumento
>    default — o `B008` do ruff rejeita a segunda forma.
> 9. **O cap de 50 do `RunRepository.list` não tem cursor.** Sem token `next` e sem total,
>    a partir da 51ª execução a interface nunca alcança as mais antigas e não dá sinal de
>    que existem. O problema é a paginação ausente, não o cap.
>
> **Acrescentado durante a Task 18:**
>
> 10. **Usar `HTTP_422_UNPROCESSABLE_CONTENT`** — o `HTTP_422_UNPROCESSABLE_ENTITY` está
>     deprecado no Starlette 1.6 instalado e emite `StarletteDeprecationWarning`.
> 11. **A asserção exaustiva de caminhos do OpenAPI precisa ganhar as rotas de `runs`.**
>     `test_the_routes_are_published_under_the_versioned_prefix` lista todos os caminhos de
>     propósito — é o que pega um router não ligado — então cada task que acrescenta rotas
>     tem que editá-la. Ponto de edição conhecido, não defeito.
> 12. **`delay` bloqueia o event loop.** É publicação síncrona, e o
>     `task_publish_retry` do Celery dorme entre tentativas: um broker inalcançável trava
>     toda requisição em voo, inclusive a do `/health` que explicaria o porquê. A Task 18
>     resolveu com `await run_in_threadpool(...)`; a Task 19 não publica, mas vale saber.

**Arquivos:**
- Criar: `apps/api/src/enxame/api/routes/runs.py`

- [ ] **Passo 1: Implementar**

```python
# apps/api/src/enxame/api/routes/runs.py
from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.deps import get_bus, get_session
from enxame.api.schemas import RunList, RunOut, RunStepOut
from enxame.db.repositories import RunRepository

router = APIRouter(prefix="/runs", tags=["runs"])

TERMINAL = {"succeeded", "failed", "exhausted", "cancelled"}


def _out(row, steps=None) -> RunOut:
    return RunOut(
        id=str(row.id),
        agent_id=str(row.agent_id),
        status=row.status,
        input=row.input,
        output=row.output,
        error=row.error,
        iterations=row.iterations,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        created_at=row.created_at,
        steps=[
            RunStepOut(
                ordinal=s.ordinal,
                iteration=s.iteration,
                type=s.type,
                payload=s.payload,
                duration_ms=s.duration_ms,
            )
            for s in (steps or [])
        ],
    )


@router.get("", response_model=RunList)
async def list_runs(
    agent_id: uuid.UUID | None = None, session: AsyncSession = Depends(get_session)
) -> RunList:
    rows = await RunRepository(session).list(agent_id)
    return RunList(items=[_out(row) for row in rows])


@router.get("/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> RunOut:
    repo = RunRepository(session)
    row = await repo.get(run_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="execução não encontrada")
    return _out(row, await repo.list_steps(run_id))


@router.get("/{run_id}/events")
async def stream_run(
    run_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    bus: RedisEventBus = Depends(get_bus),
) -> EventSourceResponse:
    """Envia primeiro o histórico persistido, depois retransmite o fluxo ao vivo.

    A ordem importa: um cliente que conecta tarde não pode perder os passos que já
    ocorreram, e o pub/sub não guarda histórico.
    """
    repo = RunRepository(session)
    run = await repo.get(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="execução não encontrada")

    async def publisher() -> AsyncIterator[dict[str, str]]:
        for step in await repo.list_steps(run_id):
            yield {
                "event": "step",
                "data": RunStepOut(
                    ordinal=step.ordinal,
                    iteration=step.iteration,
                    type=step.type,
                    payload=step.payload,
                    duration_ms=step.duration_ms,
                ).model_dump_json(),
            }

        if run.status in TERMINAL:
            yield {"event": "done", "data": f'{{"status": "{run.status}"}}'}
            return

        yield {"event": "status", "data": f'{{"status": "{run.status}"}}'}

        ordinal = len(await repo.list_steps(run_id))
        async for event in bus.subscribe(str(run_id)):
            ordinal += 1
            yield {
                "event": "step",
                "data": RunStepOut(
                    ordinal=ordinal,
                    iteration=event.iteration,
                    type=str(event.type),
                    payload=event.payload,
                    duration_ms=event.duration_ms,
                ).model_dump_json(),
            }
            await asyncio.sleep(0)
            current = await repo.get(run_id)
            await session.refresh(current)
            if current.status in TERMINAL:
                yield {"event": "done", "data": f'{{"status": "{current.status}"}}'}
                return

    return EventSourceResponse(publisher(), ping=15)
```

- [ ] **Passo 2: Verificar que a aplicação agora importa**

Executar:
```bash
cd apps/api && ANTHROPIC_API_KEY=x DATABASE_URL=postgresql+asyncpg://u:p@localhost/x \
  REDIS_URL=redis://localhost:6379/0 \
  uv run python -c "from enxame.api.main import create_app; print(len(create_app().routes))"
```
Esperado: um número maior que 10, sem `ModuleNotFoundError`.

- [ ] **Passo 3: Commit**

```bash
git add apps/api/src/enxame/api/routes/runs.py
git commit -m "feat: rotas de execução com stream SSE e histórico antes do fluxo ao vivo"
```

---

## Task 20: Docker Compose e verificação de ponta a ponta do backend

> **Notas acumuladas** (Tasks 13, 15 e 16):
>
> 1. **Esta task carrega a cobertura de integração adiada.** Os testes de integração são
>    desselecionados por padrão (`addopts` com `-m "not integration"`), então
>    `uv run pytest` fica verde sem Postgres nem Redis; aqui se roda `-m integration`.
>    Da Task 13: todos os métodos de repositório que pedem `AsyncSession` — com destaque
>    para o `add_step` (a subconsulta correlacionada rendendo 1,2,3 por run, o `RETURNING`
>    devolvendo `RunStepRow` usável, o segundo run reiniciando em 1, e dois inserts
>    concorrentes com o mesmo ordinal rejeitados pela `uq_run_steps_ordinal`), o
>    `IntegrityError`/RESTRICT do delete e o `refresh` repovoando o `selectin`.
>    Da Task 15: as seis garantias do barramento, sobretudo que a assinatura está viva
>    quando o `__aenter__` retorna e que pub/sub não faz replay para quem chega tarde.
>    Da Task 16, tudo que precisa de um Postgres de verdade: que de duas `claim`
>    concorrentes exatamente uma vence e a perdedora não escreve nada; que o `finish`
>    grava o estado terminal **depois** de a transação ter abortado (o `rollback` que
>    impede o `PendingRollbackError` — hoje só está provada a ordem das chamadas, não a
>    reação do Postgres); que uma reentrega de uma task cujo worker morreu encontra o run
>    em `running` e recusa; e o registro do worker de ponta a ponta — `celery -A
>    enxame.tasks.celery_app worker` subindo com `enxame.execute_run` no registro e
>    executando um run enfileirado pela rota.
> 2. ~~O `/health` mexe em atributo privado e falha antes de poder reportar.~~
>    **Corrigido na Task 17**, onde o arquivo é escrito: o barramento ganhou `ping()` e as
>    duas sondas são construídas dentro da região protegida. Vale o mesmo para o
>    `create_async_engine`, que levanta `ArgumentError` num `DATABASE_URL` malformado.
> 3. **`get_bus()` constrói um `RedisEventBus` — e um pool de conexões — por requisição**,
>    inclusive nas rotas que não fazem streaming. Cabe um singleton de módulo.
> 4. **Não existe `app` de módulo em `enxame.api.main`** — construí-lo no import quebrava a
>    coleta do pytest (que importa o arquivo de integração antes de desselecioná-lo) numa
>    máquina sem `ANTHROPIC_API_KEY`. O Dockerfile precisa de
>    `uvicorn --factory enxame.api.main:create_app`.
> 5. **O compose precisa passar `CORS_ORIGINS`** com a origem de onde o serviço `web` é
>    realmente servido, senão o frontend não consegue chamar a API. A Task 17 restringiu a
>    lista de origens; o curinga `*` numa API sem autenticação deixava qualquer página
>    visitada pelo operador dirigir a instância.
> 6. **Mais cobertura adiada, da Task 17:** o ramo verdadeiro das duas sondas do `/health`;
>    a constraint de nome único realmente produzindo `IntegrityError` (a suíte unitária só
>    prova a *reação* do handler a um); o `ON DELETE RESTRICT` do `agent_tools` idem; o
>    CORS como um navegador de verdade o aplica; e que `created_at` volta preenchido no 201
>    de criação — a análise offline diz que sim (o mapper prefere `eager_defaults` e o
>    asyncpg suporta RETURNING, então não há refresh preguiçoso nem `MissingGreenlet`), mas
>    é predição estática contra API privada, não ida e volta observada.
> 4. **Runs presos em `running` não têm varredura.** Um worker morto (limite rígido de
>    tempo, `revoke`, SIGKILL) deixa o run em `running`, e como `claim` só aceita
>    `pending`, toda reentrega recusa — de propósito, porque aceitar é reexecutar. Nada
>    escreve `RunStatus.CANCELLED`. A varredura de linhas velhas continua fora da Fase 1;
>    o que existe hoje é o log `run.not_claimed`.

> **Correções feitas nos rascunhos abaixo** (os arquivos no repositório são a versão
> correta):
>
> 1. **`ports: ["5432:5432"]` e `["6379:6379"]` publicavam em toda interface do host.**
>    Num laptop que um dia entre em rede não confiável, isso é um Postgres sem autenticação
>    e, abaixo dele, um Redis sem senha nenhuma, alcançáveis dessa rede. Agora
>    `127.0.0.1:5432:5432`; a porta existe só para a suíte de integração alcançar do host.
> 2. **O `CMD` do Dockerfile apontava para `enxame.api.main:app`, que não existe.** É
>    `uvicorn --factory enxame.api.main:create_app`.
> 3. **`COPY --from=ghcr.io/astral-sh/uv:latest` não é reprodutível.** Fixado em `0.12.3`.
> 4. **O container rodava como root.** Um executor de ferramenta que busca URLs arbitrárias
>    é o produto inteiro aqui; o processo que faz isso não deveria ser root. Usuário
>    `enxame` sem privilégio, criado depois dos installs.
> 5. **`make test-all` rodava exatamente o que `make test` roda.** O `addopts` do
>    `pyproject.toml` já desseleciona `integration`, então `pytest -q` sem `-m` nunca
>    tocava um teste de integração — e o alvo se anunciava como a suíte completa. Agora
>    `test-all: test test-integration`, e o `test-integration` soletra `-m integration`.
> 6. **O serviço `web` saiu do compose desta task.** `build: ./apps/web` num diretório que
>    só existe na Task 21 faz o `docker compose up` falhar — justamente a verificação que
>    esta task existe para rodar. A Task 21 acrescenta o serviço junto com o diretório.
> 7. **Acrescentados:** healthcheck no `api` (sem ele, o `depends_on` do `web` só espera o
>    container subir, não responder), `restart: unless-stopped`, e um `.dockerignore` — o
>    contexto de build ia inteiro para o daemon, `.venv` incluso, com binários da
>    plataforma errada que o `uv sync` vai reconstruir de qualquer forma.
>
> **O que continua sem verificação:** os passos 4 a 6. Docker não estava disponível na
> máquina onde isto foi escrito. Verificado offline: o YAML parseia com os cinco serviços e
> os dois volumes, o Makefile tem tabulação real em todas as sete receitas, e
> `find_app("enxame.tasks.celery_app")` resolve a app e registra `enxame.execute_run` — ou
> seja, o comando do worker está certo. **Os 26 testes de integração nunca rodaram.**

**Arquivos:**
- Criar: `apps/api/Dockerfile`
- Criar: `docker-compose.yml`
- Criar: `Makefile`

- [ ] **Passo 1: Escrever o Dockerfile**

```dockerfile
# apps/api/Dockerfile
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY alembic ./alembic
COPY src ./src

ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src

CMD ["uvicorn", "enxame.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Passo 2: Escrever o compose**

```yaml
# docker-compose.yml
services:
  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: enxame
      POSTGRES_PASSWORD: enxame
      POSTGRES_DB: enxame
    ports: ["5432:5432"]
    volumes: [pgdata:/var/lib/postgresql/data]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U enxame -d enxame"]
      interval: 5s
      timeout: 3s
      retries: 10

  redis:
    image: redis:7
    ports: ["6379:6379"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 10

  migrate:
    build: ./apps/api
    env_file: [.env]
    command: ["alembic", "upgrade", "head"]
    depends_on:
      postgres: {condition: service_healthy}

  api:
    build: ./apps/api
    env_file: [.env]
    ports: ["8000:8000"]
    volumes: [kb_files:/data/files]
    depends_on:
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
      migrate: {condition: service_completed_successfully}

  worker:
    build: ./apps/api
    env_file: [.env]
    command: ["celery", "-A", "enxame.tasks.celery_app", "worker", "--loglevel=INFO", "--concurrency=2"]
    volumes: [kb_files:/data/files]
    depends_on:
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
      migrate: {condition: service_completed_successfully}

  web:
    build: ./apps/web
    environment:
      API_URL: http://api:8000
    ports: ["3000:3000"]
    depends_on: [api]

volumes:
  pgdata:
  kb_files:
```

> O serviço `beat` chega na Fase 2, junto com a task `tick`.

- [ ] **Passo 3: Escrever o Makefile**

```makefile
# Makefile
.PHONY: up down logs migrate test seed

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api worker

migrate:
	docker compose run --rm migrate

test:
	cd apps/api && uv run pytest -m "not integration" -q

test-all:
	cd apps/api && uv run pytest -q
```

- [ ] **Passo 4: Subir e verificar a saúde**

Executar:
```bash
cp .env.example .env
# preencher ANTHROPIC_API_KEY em .env
make up
sleep 20
curl -s localhost:8000/health
```
Esperado: `{"postgres":true,"redis":true}`.

- [ ] **Passo 5: Rodar a suíte de integração contra os serviços de pé**

Executar:
```bash
cd apps/api && ANTHROPIC_API_KEY=x \
  DATABASE_URL=postgresql+asyncpg://enxame:enxame@localhost:5432/enxame \
  REDIS_URL=redis://localhost:6379/0 \
  uv run pytest -m integration -v
```
Esperado: todos os testes de `test_redis_bus.py` e `test_api_tools.py` passam.

- [ ] **Passo 6: Verificar o fluxo completo pela API**

Executar:
```bash
TOOL=$(curl -s -X POST localhost:8000/api/v1/tools -H 'content-type: application/json' -d '{
  "kind":"http","name":"get_weather",
  "description":"Consulta o clima atual de uma cidade pela latitude e longitude. Use quando o usuário perguntar sobre tempo ou temperatura.",
  "input_schema":{"type":"object","properties":{"lat":{"type":"number"},"lon":{"type":"number"}},"required":["lat","lon"]},
  "config":{"method":"GET","url_template":"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m","response_path":"current"}
}' | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

AGENT=$(curl -s -X POST localhost:8000/api/v1/agents -H 'content-type: application/json' -d "{
  \"name\":\"Assistente de Operações\",
  \"objective\":\"Você responde perguntas usando as ferramentas disponíveis. Seja direto.\",
  \"tool_ids\":[\"$TOOL\"]
}" | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

RUN=$(curl -s -X POST localhost:8000/api/v1/agents/$AGENT/run -H 'content-type: application/json' \
  -d '{"input":"Qual a temperatura em Belo Horizonte? lat -19.92 lon -43.94"}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

sleep 25
curl -s localhost:8000/api/v1/runs/$RUN | python -m json.tool
```
Esperado: `status` igual a `succeeded`, com passos de tipo `tool_call` e `tool_result` presentes e um `output` textual mencionando a temperatura.

- [ ] **Passo 7: Commit**

```bash
git add docker-compose.yml Makefile apps/api/Dockerfile
git commit -m "feat: docker compose com healthchecks e serviço de migração"
```

---

## Task 21: Frontend — scaffold e cliente de API

> **Correções feitas nos rascunhos abaixo** (os arquivos no repositório são a versão
> correta):
>
> 1. **`process.env.API_URL` não existe no browser.** Next injeta no bundle do cliente
>    apenas as variáveis com prefixo `NEXT_PUBLIC_`; qualquer outra chega como `undefined`,
>    e o `?? "http://localhost:8000"` do rascunho aponta então para a máquina do próprio
>    operador — sem erro nenhum. O rascunho da Task 22 cria o proxy BFF em
>    `app/api/[...proxy]` justamente para dar ao browser um caminho de mesma origem, mas o
>    `api.ts` nunca o usava: as duas metades do desenho discordavam, e o estrago só
>    aparecia na Task 23, onde a timeline é obrigatoriamente um client component.
>    Agora a base é escolhida por chamada: `/api` no browser, `${API_URL}/api/v1` no
>    servidor. `serverApiBase()` é exportado para os route handlers e **lança** no browser,
>    em vez de devolver resposta errada.
> 2. **`next.config.ts` estava na lista de arquivos e não era escrito em passo nenhum.**
>    Leva `output: "standalone"`, que é o que o Dockerfile multi-stage consome.
> 3. **O Dockerfile era single-stage.** Levava compilador, dependências de desenvolvimento
>    e a árvore de fontes inteira para a imagem de runtime, rodando como root. Agora três
>    estágios, `node:22-slim` fixado na mesma granularidade do `python:3.12-slim` do
>    `apps/api`, usuário `node`, e um `.dockerignore` — sem ele o `node_modules` do host
>    (binários da plataforma errada) vai inteiro para o daemon.
> 4. **O serviço `web` voltou ao compose**, com `API_URL: http://api:8000` e
>    `depends_on: {api: {condition: service_healthy}}` — a primeira página que o operador
>    abre busca dados no lado servidor, então esperar só o container subir compra uma tela
>    de erro exatamente na requisição que diria se isto funciona. Sem `env_file`: o `.env`
>    carrega `ANTHROPIC_API_KEY`, e o frontend nunca chama provedor nenhum.
> 5. **O cliente perdia o `detail` da API.** Todo handler levanta
>    `HTTPException(..., detail=...)`; `throw new Error(status + ": " + await res.text())`
>    põe JSON cru na frente do operador. Agora extrai `detail` (string ou a lista de erros
>    de validação do 422, com o campo ofensor) e guarda o status em `ApiError.status`.
> 6. **`listRuns` não aceitava filtro** embora `GET /runs` aceite `agent_id`. Sem ele, a
>    página do agente filtra em memória uma lista já cortada nas 50 execuções mais recentes
>    *de todos os agentes* — e um agente sem execuções recentes aparece com histórico vazio,
>    não truncado.
> 7. **Não havia teste nenhum no frontend.** Vitest cobrindo `lib/api.ts`, que é a única
>    peça com lógica: escolha de base, montagem de URL, o caso 204 e a extração de erro.
>    Seis mutações verificadas (base invertida nos dois sentidos, `detail` cru, 204 sem
>    guarda, filtro de `agent_id` ignorado, guarda do `serverApiBase` desarmada).
> 8. **A mensagem de commit do passo 4 estava em português.** As regras do projeto pedem
>    inglês.
> 9. **`create-next-app` hoje entrega Next 16.3**, não 15: Turbopack é o padrão (o
>    `--no-turbopack` do passo 1 não muda os scripts gerados), `params` só existe em forma
>    assíncrona, e `export const dynamic` — que as Tasks 22 e 23 usam — **deixa de existir
>    se `cacheComponents` for ligado** no `next.config.ts`. Por isso ele não está ligado.
>
> **Correções que as Tasks 22 e 23 precisam absorver:**
>
> - O route handler de SSE da Task 23 devolve `new Response(upstream.body, ...)` sem
>   repassar `upstream.status`: um 404 da API vira 200 com stream vazia, e a timeline mostra
>   silêncio em vez de "execução não encontrada".
> - O mesmo handler não repassa o header `Last-Event-ID`. Quem reconecta é o browser, que o
>   manda para o *Next*, não para a API — então a retomada que `routes/runs.py` implementa
>   nunca acontece e o cliente recebe o histórico inteiro de novo a cada queda.
> - `source.onerror = () => source.close()` na timeline desliga a reconexão automática do
>   `EventSource` em qualquer erro transitório.
> - A página do agente usa `listAgents().find(...)`; existe `GET /agents/{id}`, que é
>   `api.getAgent(id)` e distingue 404 de lista vazia.
> - Todo o texto de interface dos rascunhos está em português. As regras do projeto pedem
>   inglês em tudo que fica dentro de um arquivo-fonte, strings de interface incluídas.
> - Nada liga a página inicial a `/tools` e `/agents`: o template do `create-next-app`
>   continua sendo a home. Alguma navegação precisa entrar na Task 22.
>
> **O que continua sem verificação:** a imagem do `web` nunca foi construída e o
> `docker compose up` nunca rodou — Docker não estava disponível na máquina onde isto foi
> escrito. Verificado offline: `npm run build` (com `output: standalone`), `npm run lint`,
> os 18 testes de `lib/api.ts`, e que o YAML do compose parseia com os seis serviços.

**Arquivos:**
- Criar: `apps/web/package.json`, `apps/web/Dockerfile`, `apps/web/next.config.ts`
- Criar: `apps/web/src/lib/api.ts`

- [ ] **Passo 1: Criar o projeto Next.js**

Executar:
```bash
cd apps && npx create-next-app@latest web --typescript --tailwind --app --src-dir \
  --eslint --no-turbopack --import-alias "@/*"
```
Esperado: projeto criado em `apps/web`.

- [ ] **Passo 2: Escrever o cliente de API**

```typescript
// apps/web/src/lib/api.ts
const BASE = process.env.API_URL ?? "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}/api/v1${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`${response.status}: ${await response.text()}`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export type Tool = {
  id: string;
  kind: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
  created_at: string;
};

export type Agent = {
  id: string;
  name: string;
  objective: string;
  guidance: string | null;
  provider: string;
  model: string;
  max_iterations: number;
  status: string;
  tool_ids: string[];
  created_at: string;
};

export type RunStep = {
  ordinal: number;
  iteration: number;
  type: string;
  payload: Record<string, unknown>;
  duration_ms: number | null;
};

export type Run = {
  id: string;
  agent_id: string;
  status: string;
  input: string;
  output: string | null;
  error: string | null;
  iterations: number;
  input_tokens: number;
  output_tokens: number;
  created_at: string;
  steps: RunStep[];
};

export const api = {
  listTools: () => request<{ items: Tool[] }>("/tools").then((r) => r.items),
  createTool: (body: unknown) =>
    request<Tool>("/tools", { method: "POST", body: JSON.stringify(body) }),
  deleteTool: (id: string) => request<void>(`/tools/${id}`, { method: "DELETE" }),
  testTool: (id: string, input: Record<string, unknown>) =>
    request<{ content: string; is_error: boolean; status_code: number | null }>(
      `/tools/${id}/test`,
      { method: "POST", body: JSON.stringify({ input }) },
    ),

  listAgents: () => request<{ items: Agent[] }>("/agents").then((r) => r.items),
  createAgent: (body: unknown) =>
    request<Agent>("/agents", { method: "POST", body: JSON.stringify(body) }),
  runAgent: (id: string, input: string) =>
    request<Run>(`/agents/${id}/run`, { method: "POST", body: JSON.stringify({ input }) }),

  listRuns: () => request<{ items: Run[] }>("/runs").then((r) => r.items),
  getRun: (id: string) => request<Run>(`/runs/${id}`),
};
```

- [ ] **Passo 3: Escrever o Dockerfile do frontend**

```dockerfile
# apps/web/Dockerfile
FROM node:22-slim

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

EXPOSE 3000
CMD ["npm", "start"]
```

- [ ] **Passo 4: Commit**

```bash
git add apps/web
git commit -m "feat: scaffold do frontend e cliente de API"
```

---

## Task 22: Frontend — telas de ferramenta e agente

> **Defeitos encontrados antes de implementar** (achados durante a Task 21):
>
> 1. **O proxy BFF não pode reler `process.env.API_URL`.** Três cópias da mesma string de
>    fallback foi parte do problema original. Importar `serverApiBase` de `@/lib/api`, que
>    já resolve o base absoluto e **levanta** se for chamado no browser.
> 2. **Componentes de cliente chamam `api.*` ou `fetch("/api/...")`, nunca URL absoluta.**
>    O base é escolhido por chamada: `/api` no browser (mesma origem, via proxy),
>    `${API_URL}/api/v1` no servidor.
> 3. **Toda string de interface nos rascunhos está em português.** O CLAUDE.md manda
>    inglês em tudo que um leitor futuro encontra dentro de um arquivo de código, e isso
>    inclui o que o operador lê na tela.
> 4. **Nada liga a home a `/tools` ou `/agents`.** O template do `create-next-app` continua
>    sendo a página inicial até a Task 24 se ninguém mexer. Alguma navegação precisa
>    aparecer aqui.

**Arquivos:**
- Criar: `apps/web/src/app/tools/page.tsx`
- Criar: `apps/web/src/app/tools/tool-form.tsx`
- Criar: `apps/web/src/app/agents/page.tsx`
- Criar: `apps/web/src/app/agents/agent-form.tsx`
- Criar: `apps/web/src/app/api/[...proxy]/route.ts`

- [ ] **Passo 1: Escrever o route handler que atua como BFF**

```typescript
// apps/web/src/app/api/[...proxy]/route.ts
const BASE = process.env.API_URL ?? "http://localhost:8000";

async function forward(request: Request, params: { proxy: string[] }) {
  const path = params.proxy.join("/");
  const url = new URL(request.url);
  const target = `${BASE}/api/v1/${path}${url.search}`;

  const response = await fetch(target, {
    method: request.method,
    headers: { "content-type": "application/json" },
    body: ["GET", "HEAD"].includes(request.method) ? undefined : await request.text(),
    cache: "no-store",
  });

  return new Response(response.body, {
    status: response.status,
    headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
  });
}

export async function GET(request: Request, ctx: { params: Promise<{ proxy: string[] }> }) {
  return forward(request, await ctx.params);
}
export async function POST(request: Request, ctx: { params: Promise<{ proxy: string[] }> }) {
  return forward(request, await ctx.params);
}
export async function DELETE(request: Request, ctx: { params: Promise<{ proxy: string[] }> }) {
  return forward(request, await ctx.params);
}
```

- [ ] **Passo 2: Escrever a tela de ferramentas**

```tsx
// apps/web/src/app/tools/page.tsx
import { api } from "@/lib/api";
import { ToolForm } from "./tool-form";

export const dynamic = "force-dynamic";

export default async function ToolsPage() {
  const tools = await api.listTools();

  return (
    <main className="mx-auto max-w-4xl p-8">
      <h1 className="mb-6 text-2xl font-semibold">Ferramentas</h1>
      <ToolForm />
      <ul className="mt-8 space-y-3">
        {tools.map((tool) => (
          <li key={tool.id} className="rounded border p-4">
            <div className="flex items-center gap-2">
              <span className="rounded bg-neutral-200 px-2 py-0.5 text-xs">{tool.kind}</span>
              <span className="font-mono font-medium">{tool.name}</span>
            </div>
            <p className="mt-1 text-sm text-neutral-600">{tool.description}</p>
          </li>
        ))}
      </ul>
    </main>
  );
}
```

```tsx
// apps/web/src/app/tools/tool-form.tsx
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

const EXEMPLO_SCHEMA = JSON.stringify(
  { type: "object", properties: { id: { type: "string" } }, required: ["id"] },
  null,
  2,
);
const EXEMPLO_CONFIG = JSON.stringify(
  { method: "GET", url_template: "https://api.exemplo.com/o/{id}" },
  null,
  2,
);

export function ToolForm() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [schema, setSchema] = useState(EXEMPLO_SCHEMA);
  const [config, setConfig] = useState(EXEMPLO_CONFIG);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const response = await fetch("/api/tools", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          kind: "http",
          name,
          description,
          input_schema: JSON.parse(schema),
          config: JSON.parse(config),
        }),
      });
      if (!response.ok) throw new Error(await response.text());
      setName("");
      setDescription("");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "erro desconhecido");
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border p-4">
      <input
        className="w-full rounded border p-2"
        placeholder="nome (minúsculas, underscore)"
        value={name}
        onChange={(e) => setName(e.target.value)}
        required
      />
      <textarea
        className="w-full rounded border p-2"
        placeholder="Descrição — diga o que faz E quando usar. O modelo lê este texto para decidir."
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        rows={3}
        required
      />
      <label className="block text-sm font-medium">input_schema (JSON Schema)</label>
      <textarea
        className="w-full rounded border p-2 font-mono text-xs"
        value={schema}
        onChange={(e) => setSchema(e.target.value)}
        rows={8}
      />
      <label className="block text-sm font-medium">config</label>
      <textarea
        className="w-full rounded border p-2 font-mono text-xs"
        value={config}
        onChange={(e) => setConfig(e.target.value)}
        rows={6}
      />
      {error && <p className="text-sm text-red-600">{error}</p>}
      <button type="submit" className="rounded bg-black px-4 py-2 text-white">
        Criar ferramenta
      </button>
    </form>
  );
}
```

- [ ] **Passo 3: Escrever a tela de agentes**

```tsx
// apps/web/src/app/agents/page.tsx
import Link from "next/link";

import { api } from "@/lib/api";
import { AgentForm } from "./agent-form";

export const dynamic = "force-dynamic";

export default async function AgentsPage() {
  const [agents, tools] = await Promise.all([api.listAgents(), api.listTools()]);

  return (
    <main className="mx-auto max-w-4xl p-8">
      <h1 className="mb-6 text-2xl font-semibold">Agentes</h1>
      <AgentForm tools={tools.map((t) => ({ id: t.id, name: t.name }))} />
      <ul className="mt-8 space-y-3">
        {agents.map((agent) => (
          <li key={agent.id} className="rounded border p-4">
            <div className="flex items-center justify-between">
              <span className="font-medium">{agent.name}</span>
              <span className="text-xs text-neutral-500">{agent.model}</span>
            </div>
            <p className="mt-1 text-sm text-neutral-600">{agent.objective}</p>
            <Link
              href={`/agents/${agent.id}`}
              className="mt-2 inline-block text-sm underline"
            >
              abrir
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
```

```tsx
// apps/web/src/app/agents/agent-form.tsx
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export function AgentForm({ tools }: { tools: { id: string; name: string }[] }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [objective, setObjective] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  function toggle(id: string) {
    setSelected((current) =>
      current.includes(id) ? current.filter((x) => x !== id) : [...current, id],
    );
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    const response = await fetch("/api/agents", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name, objective, tool_ids: selected }),
    });
    if (!response.ok) {
      setError(await response.text());
      return;
    }
    setName("");
    setObjective("");
    setSelected([]);
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded border p-4">
      <input
        className="w-full rounded border p-2"
        placeholder="nome do agente"
        value={name}
        onChange={(e) => setName(e.target.value)}
        required
      />
      <textarea
        className="w-full rounded border p-2"
        placeholder="Objetivo — vira o system prompt"
        value={objective}
        onChange={(e) => setObjective(e.target.value)}
        rows={4}
        required
      />
      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">Ferramentas</legend>
        {tools.map((tool) => (
          <label key={tool.id} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={selected.includes(tool.id)}
              onChange={() => toggle(tool.id)}
            />
            <span className="font-mono">{tool.name}</span>
          </label>
        ))}
      </fieldset>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <button type="submit" className="rounded bg-black px-4 py-2 text-white">
        Criar agente
      </button>
    </form>
  );
}
```

- [ ] **Passo 4: Verificar as telas**

Executar: `make up` e abrir `http://localhost:3000/tools` e `http://localhost:3000/agents`.
Esperado: as duas telas listam e criam registros sem erro no console.

- [ ] **Passo 5: Commit**

```bash
git add apps/web/src/app
git commit -m "feat: telas de ferramenta e agente"
```

---

## Task 23: Frontend — detalhe do agente e timeline ao vivo

> **Defeitos encontrados antes de implementar** (achados durante a Task 21; três deles
> desfazem trabalho que o backend fez de propósito):
>
> 1. **A rota SSE devolve `new Response(upstream.body, {headers})` sem `status`.** Um 404
>    da API vira 200 com stream vazio, e a timeline mostra silêncio em vez de "execução não
>    encontrada". Repassar `status: upstream.status`.
> 2. **A rota SSE descarta o `Last-Event-ID`.** Na reconexão o browser manda o cabeçalho
>    para o *Next*, não para a API — então o stream retomável que a Task 19 construiu em
>    torno do ordinal nunca retoma, e o cliente recebe o histórico inteiro de novo a cada
>    queda. Encaminhar o cabeçalho.
> 3. **`source.onerror = () => source.close()` mata a reconexão automática do
>    `EventSource`.** Qualquer erro transitório encerra a timeline de vez, o que agrava o
>    item 2 em vez de contorná-lo.
> 4. **`listRuns()` sem `agentId` não trunca a história de um agente — ela some.** O cap de
>    50 do `GET /runs` é global, então filtrar no cliente (`(await api.listRuns()).filter`)
>    mostra **zero** execuções assim que existirem 50 mais recentes de outros agentes. O
>    filtro é `agent_id`, no servidor.
> 5. **Usar `serverApiBase()` na rota de stream** (`app/api/stream/[runId]/route.ts`, que
>    vence o `[...proxy]` por especificidade) e `isRunFinished()` em vez de lista de status
>    escrita à mão.
> 6. **`CORS_ORIGINS` só passa a importar se o `EventSource` apontar direto para :8000.**
>    Pelo proxy, o browser não faz requisição cross-origin nenhuma — Next→API é
>    servidor-a-servidor, sem `Origin` e sem preflight.
> 7. **`agents.find((a) => a.id === id)` (linha ~5032) existindo `GET /agents/{id}`.** Usar
>    `api.getAgent(id)`, acrescentado na Task 21. Este item estava por engano no bloco da
>    Task 22, que não tem página de agente único — o alvo é esta task.
> 8. **`/agents/{id}` só passa a existir aqui.** A lista de agentes da Task 22 já linka
>    para lá, então esse link dá 404 até esta task entrar (`typedRoutes` está desligado,
>    então não é erro de build).
> 9. **O proxy exporta só GET, POST e DELETE.** `POST /agents/{id}/run` está coberto; um
>    verbo novo sem export faz o Next responder 405.

**Arquivos:**
- Criar: `apps/web/src/app/agents/[id]/page.tsx`
- Criar: `apps/web/src/app/agents/[id]/run-trigger.tsx`
- Criar: `apps/web/src/app/runs/[id]/page.tsx`
- Criar: `apps/web/src/app/runs/[id]/timeline.tsx`
- Criar: `apps/web/src/app/api/stream/[runId]/route.ts`

- [ ] **Passo 1: Escrever o route handler de SSE**

```typescript
// apps/web/src/app/api/stream/[runId]/route.ts
const BASE = process.env.API_URL ?? "http://localhost:8000";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, ctx: { params: Promise<{ runId: string }> }) {
  const { runId } = await ctx.params;
  const upstream = await fetch(`${BASE}/api/v1/runs/${runId}/events`, {
    headers: { accept: "text/event-stream" },
    cache: "no-store",
  });

  return new Response(upstream.body, {
    headers: {
      "content-type": "text/event-stream",
      "cache-control": "no-cache, no-transform",
      connection: "keep-alive",
    },
  });
}
```

- [ ] **Passo 2: Escrever o detalhe do agente com disparo manual**

```tsx
// apps/web/src/app/agents/[id]/page.tsx
import { notFound } from "next/navigation";

import { api } from "@/lib/api";
import { RunTrigger } from "./run-trigger";

export const dynamic = "force-dynamic";

export default async function AgentPage(props: { params: Promise<{ id: string }> }) {
  const { id } = await props.params;
  const agents = await api.listAgents();
  const agent = agents.find((a) => a.id === id);
  if (!agent) notFound();

  const runs = (await api.listRuns()).filter((r) => r.agent_id === id);

  return (
    <main className="mx-auto max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">{agent.name}</h1>
      <p className="mt-1 text-sm text-neutral-600">{agent.objective}</p>

      <div className="mt-6">
        <RunTrigger agentId={agent.id} />
      </div>

      <h2 className="mt-10 mb-3 text-lg font-medium">Execuções</h2>
      <ul className="space-y-2">
        {runs.map((run) => (
          <li key={run.id} className="rounded border p-3 text-sm">
            <a href={`/runs/${run.id}`} className="underline">
              {run.id.slice(0, 8)}
            </a>
            <span className="ml-3 rounded bg-neutral-200 px-2 py-0.5 text-xs">{run.status}</span>
            <span className="ml-3 text-neutral-500">{run.input.slice(0, 80)}</span>
          </li>
        ))}
      </ul>
    </main>
  );
}
```

```tsx
// apps/web/src/app/agents/[id]/run-trigger.tsx
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export function RunTrigger({ agentId }: { agentId: string }) {
  const router = useRouter();
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    const response = await fetch(`/api/agents/${agentId}/run`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ input }),
    });
    setBusy(false);
    if (!response.ok) return;
    const run = await response.json();
    router.push(`/runs/${run.id}`);
  }

  return (
    <form onSubmit={submit} className="space-y-2 rounded border p-4">
      <textarea
        className="w-full rounded border p-2"
        placeholder="O que o agente deve fazer agora?"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        rows={3}
        required
      />
      <button
        type="submit"
        disabled={busy}
        className="rounded bg-black px-4 py-2 text-white disabled:opacity-50"
      >
        {busy ? "disparando..." : "Executar agora"}
      </button>
    </form>
  );
}
```

- [ ] **Passo 3: Escrever a timeline**

```tsx
// apps/web/src/app/runs/[id]/page.tsx
import { api } from "@/lib/api";
import { Timeline } from "./timeline";

export const dynamic = "force-dynamic";

export default async function RunPage(props: { params: Promise<{ id: string }> }) {
  const { id } = await props.params;
  const run = await api.getRun(id);

  return (
    <main className="mx-auto max-w-4xl p-8">
      <h1 className="text-2xl font-semibold">Execução {run.id.slice(0, 8)}</h1>
      <p className="mt-1 text-sm text-neutral-600">{run.input}</p>
      <Timeline runId={run.id} initialSteps={run.steps} initialStatus={run.status} />
    </main>
  );
}
```

```tsx
// apps/web/src/app/runs/[id]/timeline.tsx
"use client";

import { useEffect, useState } from "react";

type Step = {
  ordinal: number;
  iteration: number;
  type: string;
  payload: Record<string, unknown>;
  duration_ms: number | null;
};

const LABEL: Record<string, string> = {
  text: "Resposta",
  thinking: "Raciocínio",
  tool_call: "Chamada de ferramenta",
  tool_result: "Resultado da ferramenta",
  retrieval: "Busca em base",
  error: "Erro",
};

export function Timeline({
  runId,
  initialSteps,
  initialStatus,
}: {
  runId: string;
  initialSteps: Step[];
  initialStatus: string;
}) {
  const [steps, setSteps] = useState<Step[]>(initialSteps);
  const [status, setStatus] = useState(initialStatus);

  useEffect(() => {
    if (["succeeded", "failed", "exhausted", "cancelled"].includes(initialStatus)) return;

    const source = new EventSource(`/api/stream/${runId}`);

    source.addEventListener("step", (event) => {
      const step = JSON.parse((event as MessageEvent).data) as Step;
      setSteps((current) =>
        current.some((s) => s.ordinal === step.ordinal) ? current : [...current, step],
      );
    });
    source.addEventListener("done", (event) => {
      setStatus((JSON.parse((event as MessageEvent).data) as { status: string }).status);
      source.close();
    });
    source.onerror = () => source.close();

    return () => source.close();
  }, [runId, initialStatus]);

  return (
    <section className="mt-6">
      <span className="rounded bg-neutral-200 px-2 py-0.5 text-xs">{status}</span>
      <ol className="mt-4 space-y-3">
        {steps.map((step) => (
          <li key={step.ordinal} className="rounded border p-3">
            <div className="flex items-center gap-2 text-xs text-neutral-500">
              <span>#{step.ordinal}</span>
              <span>iteração {step.iteration}</span>
              <span className="font-medium text-neutral-800">
                {LABEL[step.type] ?? step.type}
              </span>
            </div>
            <pre className="mt-2 overflow-x-auto whitespace-pre-wrap text-sm">
              {step.type === "text"
                ? String(step.payload.text ?? "")
                : JSON.stringify(step.payload, null, 2)}
            </pre>
          </li>
        ))}
      </ol>
    </section>
  );
}
```

- [ ] **Passo 4: Verificar a timeline ao vivo**

Executar: com `make up`, criar ferramenta e agente pela interface, disparar em `/agents/{id}` e observar `/runs/{id}`.
Esperado: os passos aparecem incrementalmente sem recarregar a página, e o rótulo de status muda para `succeeded` ao final.

- [ ] **Passo 5: Commit**

```bash
git add apps/web/src/app
git commit -m "feat: detalhe do agente e timeline de execução em tempo real"
```

---

## Task 24: Verificação final da fase

> **RESULTADO DA VERIFICAÇÃO** (13/08, com Docker de pé). O inventário abaixo foi escrito
> ao fim da Task 23, quando nada havia rodado. Confrontado item a item:
>
> - ✅ **`make up` roda.** As cinco imagens sobem; `depends_on` respeita a ordem
>   postgres → migrate (sai) → api (healthy) → web. `curl localhost:8000/health` →
>   `{"postgres":true,"redis":true}` (CA1).
> - ✅ **Os 26 testes de integração passam**, e passam **repetidamente** — dois defeitos
>   reais foram descobertos aqui e corrigidos: o engine em global de módulo compartilhado
>   entre event loops do pytest, e nomes fixos num banco que persiste.
> - ✅ **As páginas renderizam contra uma API viva** — `/`, `/tools` e `/agents` respondem
>   200, o proxy BFF `/api/tools` alcança a API e devolve dados reais, e o painel de "nenhum
>   provedor configurado" aparece corretamente quando não há chave.
> - ✅ **O worker registra `enxame.execute_run`** e fica `ready` — a correção do
>   `autodiscover_tasks` da Task 16 confirmada contra um broker de verdade.
> - ✅ **O passo 6 rodou** (13/08, Gemini via AI Studio). Ferramenta de clima → agente →
>   disparo → `succeeded`, com passos `tool_call` → `tool_result` → `text` e saída
>   *"The temperature in Belo Horizonte is 15.7°C."* (397 tokens de entrada, 148 de saída,
>   2 iterações). **CA4** confirmado no stream ao vivo: `status`, três frames `step` com o
>   ordinal como `id` SSE, e `done`.
> - 🐛 **E foi rodando que apareceu o pior defeito da fase.** A *segunda* execução de um
>   mesmo processo worker falhava com `RuntimeError: got Future attached to a different
>   loop`: `asyncio.run` constrói um loop por task e o engine mora num global de módulo, de
>   modo que o pool sobrevive ao loop que abriu suas conexões. Um único teste ponta a ponta
>   nunca pegaria — só o segundo pega. Corrigido com `dispose_engine()` no `finally` da
>   task; três execuções seguidas passam.
> - 🐛 **Segundo defeito, também só visível ao rodar:** `DEFAULT_MODEL` era ignorado.
>   O Pydantic **não valida o *default* de um campo**, então um `provider` omitido pulava
>   inteiramente a recusa de provedor não configurado — o agente ia para o banco e falhava
>   na execução, que é exatamente o que aquele validador existe para impedir.
> - ⏸️ Segue sem cobertura: harness de componente (sem jsdom/RTL), reconexão do
>   `EventSource` após queda, e os quatro `StepType` que nada emite.

> **Inventário original** (escrito ao fim da Task 23, antes de qualquer execução):
>
> 1. **`make up` nunca rodou.** Nenhuma imagem foi construída: nem a da API, nem a do
>    `web`. O Dockerfile do frontend, o usuário não-root, o `.next/standalone`, o binding
>    de `HOSTNAME`/`PORT` e o `depends_on: service_healthy` são todos não verificados.
> 2. **Os 26 testes de integração continuam desselecionados.** Isso inclui o
>    `test_api_runs.py`, único lugar onde um `RedisEventBus` real e ordinais atribuídos por
>    INSERT real encontram o stream SSE. A correção da marca d'água contígua está provada
>    só contra duplos; que um barramento real *consiga* produzir buraco no meio do stream é
>    inferido do `_publish` engolir falhas, não observado.
> 3. **Nenhuma página jamais renderizou contra uma API viva.** Não existe harness de
>    componente (sem jsdom, sem RTL): `timeline.tsx`, `run-trigger.tsx` e as páginas não
>    são cobertas por `npm run test`. O que se sabe delas veio de um `next start` contra
>    uma **API stub**, dirigido por Playwright — não commitado, não roda em CI.
> 4. **Nunca exercitado nem contra o stub:** o ramo de reconexão após queda; o browser de
>    verdade reenviando `Last-Event-ID` (provou-se que a rota *encaminha* o cabeçalho, com
>    curl, não que o browser o mande); o `router.refresh()` no `done` preenchendo
>    `output`/`error`; o caminho 503 do disparo; `API_URL=http://api:8000` na rede do
>    compose; execução com payload grande ou muitos passos.
> 5. **Nenhuma chamada real a provedor jamais aconteceu.** O passo 6 da Task 20 — criar
>    ferramenta, agente, disparar e ver `succeeded` com `tool_call` e `tool_result` — é o
>    primeiro momento em que o produto inteiro é exercido, e nunca ocorreu.
> 6. **Quatro dos oito `StepType` são inalcançáveis hoje** — só `text`, `tool_call` e
>    `tool_result` são emitidos em algum lugar de `src/enxame`. Não é defeito; é fato a
>    saber antes de tratar o mapa de rótulos da timeline como coberto por observação.
> 7. **Limite conhecido, não corrigido:** se o `parseStep` descartar um frame malformado,
>    aquele passo fica ausente da página até um reload — o estado do cliente nunca é
>    ressemeado a partir do servidor, nem pelo `router.refresh()` do `done`.
> 8. **O portão de agente pausado é inalcançável pela API** (Task 18): nenhuma rota escreve
>    `agent.status` nem `paused_reason`. E **nenhuma rota altera `enabled` de ferramenta**
>    (Task 22): não há PATCH nem PUT em lugar nenhum da API.
> 9. **Runs presos em `running` não têm varredura** (Task 16), e nada escreve
>    `RunStatus.CANCELLED`.

- [ ] **Passo 1: Rodar a suíte completa sem tocar em provedor**

Executar: `cd apps/api && uv run pytest -m "not integration" -q`
Esperado: todos os testes unitários passam; nenhuma chamada de rede a provedor de LLM.

- [ ] **Passo 2: Rodar a suíte de integração**

Executar:
```bash
cd apps/api && ANTHROPIC_API_KEY=x \
  DATABASE_URL=postgresql+asyncpg://enxame:enxame@localhost:5432/enxame \
  REDIS_URL=redis://localhost:6379/0 \
  uv run pytest -m integration -q
```
Esperado: todos passam.

- [ ] **Passo 3: Verificar os critérios de aceite alcançáveis nesta fase**

| Critério | Como verificar |
| --- | --- |
| CA1 | `cp .env.example .env`, preencher a chave, `make up`, `curl localhost:8000/health` retorna ambos `true` |
| CA3 | Criar ferramenta e agente pela interface, sem tocar em banco |
| CA4 | A timeline em `/runs/{id}` atualiza sem recarregar, mostrando `tool_call` e `tool_result` |
| CA5 | `make test` passa sem `ANTHROPIC_API_KEY` real |

> CA2 (semeadura) e CA6 (pipeline encadeado) pertencem às Fases 4 e 2 respectivamente.

- [ ] **Passo 4: Commit final da fase**

```bash
git add -A
git commit -m "chore: conclui a Fase 1 — esqueleto vertical funcional"
```

---

## Rastreabilidade

| Entrega do spec | Tasks |
| --- | --- |
| F1.1 compose com healthchecks e migração | 20 |
| F1.2 camadas, protocolos e fronteira `graph/` | 3, 10, 12 |
| F1.3 tabelas com `kind` + `config` | 4 |
| F1.4 `ToolExecutor` por `kind` com guarda de SSRF | 5, 6, 7, 8 |
| F1.5 grafo de nó único com ferramentas dinâmicas | 9, 10 |
| F1.6 tradução de eventos e SSE | 12, 14, 15, 19 |
| F1.7 telas `/tools`, `/agents`, `/runs/{id}` | 21, 22, 23 |
| F1.8 duplos de teste e cobertura | 11, 14, 24 |
