# enxame — Especificação de Design

| | |
| --- | --- |
| **Versão** | 2.1 |
| **Data** | 2026-08-09 |
| **Status** | Aprovado |
| **Autor** | Lucas Cota Dornelas |

**Histórico de revisões**

| Versão | Alteração |
| --- | --- |
| 1.0 | Especificação inicial: runtime próprio, provedor único (Anthropic), agente isolado por execução |
| 2.0 | Adoção do LangGraph como runtime; multi-agente e encadeamento entram no escopo; agnosticismo de provedor; embeddings configuráveis por base de conhecimento |
| 2.1 | Ferramentas passam a ter tipo (`kind` + `config`); novo tipo `transform` para tratamento determinístico de dados por expressão |

---

## Sumário

1. [Visão geral](#1-visão-geral)
2. [Decisões de arquitetura](#2-decisões-de-arquitetura)
3. [Arquitetura de sistema](#3-arquitetura-de-sistema)
4. [Modelo de dados](#4-modelo-de-dados)
5. [Comportamento do sistema](#5-comportamento-do-sistema)
6. [Interfaces](#6-interfaces)
7. [Qualidade](#7-qualidade)
8. [Plano de entrega](#8-plano-de-entrega)

---

## 1. Visão geral

### 1.1 Objetivo

`enxame` é uma plataforma auto-hospedada para automação operacional por agentes de IA. Pela interface web, o usuário cadastra **ferramentas**, **agentes**, **gatilhos** e **bases de conhecimento**; os agentes executam automaticamente quando os gatilhos disparam.

O projeto é de estudo e portfólio. Duas consequências orientam as decisões desta especificação:

1. O backend é em Python por decisão de aprendizado. O frontend é TypeScript/Next.js, onde já há domínio consolidado.
2. Não há autenticação. É um sistema single-tenant que sobe integralmente com `docker compose up`.

**Referência de produto:** Paperclip AI, orquestrador open-source de times de agentes. Aproveita-se dele o modelo de *heartbeat* (agentes acordam por agendamento ou evento) e a governança de custo por agente. Não se aproveita a metáfora de "empresa autônoma" com papéis organizacionais.

### 1.2 Princípios de design

Aplicados de forma consistente ao longo do documento; cada decisão relevante referencia o princípio que a sustenta.

| # | Princípio | Aplicação |
| --- | --- | --- |
| P1 | Construir o que é o produto, adotar o que é encanamento | §2.1 |
| P2 | Dependências externas ficam atrás de protocolos de domínio | §3.2 |
| P3 | Falha de componente não derruba a execução; falha de execução é sempre registrada | §5.6 |
| P4 | Toda automação tem teto — de iterações, de profundidade, de tempo e de custo | §5.5 |
| P5 | O que o agente decidiu, e por quê, é visível na interface | §5.1, §6.4 |
| P6 | Abstração que esconde diferença relevante entre provedores é abstração mentirosa | §2.3 |

### 1.3 Escopo

#### 1.3.1 Composição de agentes

A plataforma suporta arquiteturas compostas, por dois mecanismos distintos e complementares:

| Mecanismo | Definição | Implementação |
| --- | --- | --- |
| **Encadeamento** | A conclusão de uma execução dispara outro agente | Tipo de gatilho `agent_completion` (§5.2.1) |
| **Delegação** | Um coordenador aciona subagentes dentro da mesma execução | Nó `delegate` no grafo (§5.2.2) |

O encadeamento atende casos de pipeline com etapas independentes no tempo. A delegação atende subtarefas de uma mesma decisão, e é o que exige runtime de grafo (§2.2).

#### 1.3.2 Fora de escopo

- Autenticação, multi-tenancy e cobrança
- **Execução de código arbitrário** fornecido pelo usuário. Transformação de dados é atendida por expressões declarativas (§4.2.3), que não são Turing-completas e dispensam isolamento
- Deploy em nuvem; o alvo é `docker compose` local
- Treinamento ou ajuste fino de modelos

### 1.4 Critérios de aceite

O projeto está concluído quando, a partir de um clone limpo:

| # | Critério |
| --- | --- |
| CA1 | `cp .env.example .env`, preencher `ANTHROPIC_API_KEY` e `docker compose up` sobem a plataforma sem passo manual adicional |
| CA2 | Existe um agente semeado, funcional sem configuração, disparável em um clique |
| CA3 | É possível criar ferramenta, agente e gatilho pela interface, sem acesso a banco ou arquivos |
| CA4 | Uma execução exibe, em tempo real, cada passo de raciocínio e cada chamada de ferramenta |
| CA5 | `make test` executa a suíte completa sem consumir a API de nenhum provedor |
| CA6 | É possível compor um pipeline de dois ou mais agentes encadeados pela interface |

### 1.5 Glossário

| Termo | Definição |
| --- | --- |
| **Ferramenta** (*tool*) | Chamada HTTP descrita declarativamente, disponibilizada ao agente |
| **Agente** | Configuração de objetivo, modelo, ferramentas, bases e subagentes |
| **Gatilho** (*trigger*) | Condição que inicia uma execução: cron, webhook, manual ou conclusão de outro agente |
| **Execução** (*run*) | Uma invocação de um agente, do disparo ao estado terminal |
| **Passo** (*step*) | Evento atômico dentro de uma execução: raciocínio, texto, chamada de ferramenta, recuperação, delegação |
| **Encadeamento** | Sequência de execuções ligadas por `parent_run_id` |
| **Delegação** | Acionamento de um subagente dentro de uma mesma execução |
| **Coordenador** | Agente que possui subagentes configurados |

---

## 2. Decisões de arquitetura

### 2.1 Build vs. buy

A decisão de adotar ou construir é tomada por camada, não em bloco. Critério aplicado (P1):

| Camada | Decisão | Racional |
| --- | --- | --- |
| Abstração de provedor de LLM | Adotar — `langchain-*` | Normalização mecânica, sem valor de aprendizado e com muitas arestas por provedor |
| Runtime do agente | Adotar — LangGraph | §2.2 |
| Ferramentas e executor HTTP | Construir | Núcleo do produto e fonte de diferenciação (§4.2) |
| Domínio: gatilhos, agendamento, custo, governança, auditoria | Construir | É a plataforma; nenhuma biblioteca a entrega |
| Composição entre execuções | Construir — tipo de gatilho | Encaixa no modelo de gatilhos existente; não requer grafo |
| Chunking de documentos | Adotar — `langchain-text-splitters` | Pacote avulso e leve; reimplementar splitter recursivo é retrabalho conhecido |
| Armazenamento e busca vetorial | Construir — SQL direto | Requer dimensão por base (§4.5), metadados próprios e controle do índice |

### 2.2 Runtime do agente: LangGraph

**Contexto.** O escopo inclui delegação a subagentes dentro de uma execução (§1.3.1). Um coordenador que delega, agrega resultados e decide continuar ou encerrar é, estruturalmente, um grafo de estado com ciclos e arestas condicionais.

**Decisão.** Adotar LangGraph como runtime de execução dos agentes.

**Racional.** As capacidades exigidas pelo escopo já são o objeto da biblioteca:

| Capacidade | Necessidade no projeto |
| --- | --- |
| Grafo com ciclos e arestas condicionais | Loop de tool-calling (caso simples) e delegação (caso real) |
| Checkpoint durável | Retomar execução interrompida a partir do último passo |
| Streaming de eventos por nó | Alimenta a timeline em tempo real (§6.2) sem instrumentação manual |
| Normalização entre provedores | A mesma definição de ferramenta funciona em provedores distintos |

**Consequências.** O loop de tool-calling deixa de ser código próprio. O aprendizado desloca-se da mecânica de baixo nível para o projeto de uma plataforma sobre um runtime de agentes. A mecânica permanece visível na tradução de eventos do grafo para o modelo de domínio (§3.5.6), que é escrita manualmente.

**Alternativas consideradas.** Loop manual — descartada por reimplementar coordenação de forma inferior. Pydantic AI — adequada para agente único, sem primitivas de grafo. LiteLLM com loop manual — resolveria apenas o agnosticismo de provedor, não a coordenação.

### 2.3 Agnosticismo de provedor

**Decisão.** Provedor e modelo são configuração por agente. `langchain-core` normaliza mensagens, definição de ferramentas e tool-calling.

**Limite explícito** (P6). Os parâmetros de maior impacto na qualidade não possuem equivalência entre provedores:

| Parâmetro | Anthropic | OpenAI |
| --- | --- | --- |
| Raciocínio estendido | `thinking={"type": "adaptive"}` | `reasoning_effort`, apenas em modelos de raciocínio |
| Profundidade e custo | `output_config={"effort": ...}` | Sem equivalente direto |
| Cache de prompt | `cache_control` explícito por bloco | Automático, sem controle |
| Teto de saída | `max_tokens` | Varia por modelo |

**Implementação.** A tabela `agents` possui a coluna `provider_params JSONB`, repassada como `model_kwargs`. Um registro de capacidades em `domain/providers.py` descreve, por provedor, quais parâmetros são aceitos e seus domínios de valor. A interface consulta esse registro (`GET /providers`) e renderiza o formulário correspondente. Valores incompatíveis são rejeitados na validação do agente, não em tempo de execução.

**Padrões da plataforma.** Provedor `anthropic`, modelo `claude-opus-5`, raciocínio adaptativo, `effort` médio, `max_tokens` 16000. O sumarizador de memória (§5.3) usa `claude-haiku-4-5` com `effort` baixo.

### 2.4 Registro de decisões

| # | Decisão | Alternativas | Racional |
| --- | --- | --- | --- |
| D1 | Python no backend | TypeScript full-stack | Objetivo declarado de aprendizado |
| D2 | Celery + Redis | Postgres como fila; Temporal | Padrão de mercado em Python; Beat resolve agendamento |
| D3 | LangGraph como runtime | Loop manual; Pydantic AI; LiteLLM | §2.2 |
| D4 | LangGraph confinado em `graph/` | Tipos da biblioteca por todo o código | Permite testar sem o framework e substituí-lo sem afetar domínio, API ou banco |
| D5 | Ferramentas declarativas | Código em sandbox; MCP | Cobre a maioria dos casos sem investir o projeto em isolamento de execução |
| D6 | Encadeamento como gatilho | Modelar o pipeline como grafo único | Herda histórico, custo, idempotência e governança já existentes |
| D7 | Varredura periódica no Beat | Scheduler dinâmico com backend em banco | Menos componentes; agendamento em código testável |
| D8 | Busca semântica como ferramenta | RAG pré-injetado no prompt | Economiza tokens, permite refinamento iterativo e torna a recuperação auditável (P5) |
| D9 | Memória por sumário incremental | Concatenação dos últimos N; sumarização sob demanda | Custo constante e fora do caminho crítico |
| D10 | Uma tabela de chunks por dimensão | Dimensão fixa; coluna sem dimensão declarada | Permite provedores distintos por base; preserva o índice HNSW |
| D11 | `provider_params` explícito | Abstração uniforme entre provedores | P6 |
| D12 | Langfuse self-hosted | LangSmith | LangSmith é SaaS e violaria CA1 |
| D13 | Nomenclatura genérica no código | Metáfora do enxame nas entidades | Vocabulário compartilhado com a literatura de agentes |
| D14 | `uv` | `poetry`; `pip` | Tempo de rebuild de imagem; padrão em projetos Python recentes |
| D15 | Segredos por variável de ambiente com prefixo | Segredos cifrados em banco | Gestão de chave de cifração não agrega ao objetivo |
| D16 | Transformação por expressão JMESPath | Sandbox Python (container efêmero ou WASM) | Elimina a necessidade de isolamento por construção; cobre filtro, agregação e reshape, que são a maioria dos casos. Sandbox permanece caminho de evolução, não da v1 |
| D17 | `tools.kind` + `tools.config JSONB` | Colunas achatadas de HTTP | Suporta múltiplos tipos sem colunas anuláveis nem migração com dados em produção; reflete a pluralidade que o runtime já possui |
| D18 | `transform` aceita referência a passo anterior | Apenas dados inline | Dados inline trafegam duas vezes pelo contexto e anulam a economia; a referência aproveita `run_steps` já persistido |

---

## 3. Arquitetura de sistema

### 3.1 Componentes

| Serviço | Porta | Responsabilidade |
| --- | --- | --- |
| `web` | 3000 | Next.js — painel e BFF; repassa SSE ao navegador |
| `api` | 8000 | FastAPI — CRUD, ingress de webhooks, stream SSE |
| `worker` | — | Celery worker — executa runs e ingestão de documentos |
| `beat` | — | Celery Beat — dispara a task `tick` a cada minuto |
| `postgres` | 5432 | Postgres 16 com extensão `pgvector` |
| `redis` | 6379 | Broker, result backend e pub/sub de eventos de execução |
| `langfuse` | 3001 | Tracing de execuções, self-hosted. Opcional (§7.2) |

**Imagem compartilhada.** `api`, `worker` e `beat` usam a mesma imagem com comandos distintos, garantindo paridade de código entre os três.

**Ordem de inicialização.** `postgres` e `redis` declaram healthcheck; os serviços dependentes usam `depends_on: condition: service_healthy`. Migrações rodam em um serviço `migrate` de execução única (`alembic upgrade head`), aguardado com `condition: service_completed_successfully`. Migrar no entrypoint do `api` introduz condição de corrida com múltiplas réplicas.

**Armazenamento de arquivos.** Volume nomeado, acessado pelo protocolo `Storage`. Substituição por S3 ou MinIO é uma implementação adicional, não uma refatoração.

### 3.2 Organização do código

Nem Celery nem LangGraph podem alcançar o domínio (P2).

```
domain/                  entidades e regras — sem imports de infraestrutura
  models.py              entidades
  providers.py           registro de capacidades por provedor (§2.3)
  pricing.py             tabela de preços por modelo
  protocols.py           AgentRuntime, ToolExecutor, Embedder, Storage, Queue, Clock

services/                casos de uso — dependem apenas de domain/
  run_executor.py        orquestra a execução; traduz eventos do grafo
  trigger_scheduler.py   cálculo e disparo de agendamento
  chaining.py            gatilhos agent_completion e guarda de ciclo
  knowledge.py           ingestão e busca
  memory.py              sumário incremental
  cost.py                cálculo e teto de custo

graph/                   única pasta que importa LangGraph
  builder.py             monta o StateGraph a partir de um Agent
  state.py               definição do estado
  nodes.py               nós: model, tools, delegate
  tools.py               JSON Schema → StructuredTool
  checkpoint.py          checkpointer Postgres

adapters/                implementações concretas
  langgraph_runtime.py   AgentRuntime — fronteira com graph/
  chat_models.py         fábrica de chat model por provedor
  http_tool.py           ToolExecutor com guarda de SSRF
  embedders.py           Embedder — fastembed e OpenAI
  celery_queue.py        Queue
  local_storage.py       Storage

api/                     rotas FastAPI e schemas Pydantic
tasks/                   tasks Celery — resolvem dependências e chamam serviços
db/                      modelos SQLAlchemy, repositórios, migrações Alembic
```

**Fronteira crítica.** `services/` conhece apenas o protocolo `AgentRuntime`, cujo método de execução retorna um stream de `AgentEvent` — tipos de domínio. Nenhum objeto da biblioteca atravessa essa fronteira. É o que viabiliza testar serviços sem o framework (§7.1) e substituí-lo sem impacto em domínio, API ou banco (D4).

### 3.3 Estrutura do repositório

```
enxame/
├── docker-compose.yml
├── .env.example
├── Makefile                      up · down · test · migrate · seed · logs
├── docs/superpowers/specs/
├── apps/
│   ├── api/
│   │   ├── Dockerfile
│   │   ├── pyproject.toml        dependências (uv)
│   │   ├── uv.lock               versionado
│   │   ├── alembic/
│   │   ├── src/enxame/
│   │   └── tests/
│   │       ├── unit/
│   │       ├── integration/
│   │       └── fixtures/llm/     respostas roteirizadas
│   └── web/
│       ├── Dockerfile
│       ├── package.json
│       └── src/app/
└── seeds/
```

### 3.4 Configuração

Carregada por `pydantic-settings` em uma classe `Settings`. Não há leitura direta de variáveis de ambiente fora dela.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | — | **Obrigatória.** Única credencial exigida (CA1) |
| `OPENAI_API_KEY` | — | Opcional; necessária apenas se algum agente ou base usar OpenAI |
| `DATABASE_URL` | `postgresql+asyncpg://…` | Conexão com Postgres |
| `REDIS_URL` | `redis://redis:6379/0` | Broker e pub/sub |
| `DEFAULT_PROVIDER` | `anthropic` | Provedor padrão de novos agentes |
| `DEFAULT_MODEL` | `claude-opus-5` | Modelo padrão |
| `MAX_ITERATIONS` | `15` | Teto padrão de iterações do grafo |
| `MAX_CHAIN_DEPTH` | `5` | Profundidade máxima de encadeamento (§5.2.1) |
| `RUN_SOFT_TIME_LIMIT` | `600` | Segundos até o Celery abortar uma execução |
| `TOOL_TIMEOUT` | `30` | Timeout de ferramenta HTTP |
| `TOOL_MAX_RESPONSE_BYTES` | `1048576` | Corte de resposta de ferramenta |
| `TOOL_ALLOW_PRIVATE_IPS` | `false` | Escape hatch exclusivo para desenvolvimento local (§7.3) |
| `DEFAULT_EMBEDDING_PROVIDER` | `fastembed` | Padrão de novas bases |
| `DEFAULT_EMBEDDING_MODEL` | `intfloat/multilingual-e5-small` | 384 dimensões |
| `LANGFUSE_HOST` | `http://langfuse:3001` | Tracing; vazio desabilita |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | — | Geradas na primeira execução do Langfuse |
| `LOG_LEVEL` | `INFO` | |

**Segredos de ferramentas.** Residem no ambiente do container com o prefixo obrigatório `TOOL_SECRET_`. A tabela `tools` armazena apenas o nome da variável. O prefixo é a fronteira de segurança: sem ele, uma ferramenta cadastrada poderia referenciar `ANTHROPIC_API_KEY` e exfiltrá-la.

### 3.5 Runtime do agente

Cada agente é compilado em um `StateGraph` no momento da execução, a partir de sua configuração em banco. O grafo não é persistido como definição — é derivado, de modo que editar o agente altera o comportamento da próxima execução sem migração.

#### 3.5.1 Estado

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    run_id: UUID
    iteration: int
    delegations: list[DelegationRecord]   # apenas em coordenadores
```

#### 3.5.2 Topologia

```
        ┌──────────┐
   ─────▶  model   │──── sem tool_calls ────▶ END
        └────┬─────┘
             │ com tool_calls
       ┌─────┴──────┐
       ▼            ▼
  ┌─────────┐  ┌──────────┐
  │  tools  │  │ delegate │   (apenas em coordenadores)
  └────┬────┘  └────┬─────┘
       └──────┬─────┘
              ▼  retorna a model
```

| Nó | Responsabilidade |
| --- | --- |
| `model` | Invoca o chat model com as mensagens e ferramentas vinculadas |
| `tools` | Executa ferramentas HTTP em paralelo via `ToolExecutor` e retorna `ToolMessage` |
| `delegate` | Invoca um subagente como sub-grafo, com estado isolado |

A aresta condicional após `model` roteia por presença e tipo de `tool_call`. O teto de iterações é aplicado tanto pelo `recursion_limit` do grafo quanto por verificação explícita no nó — o `recursion_limit` isoladamente levanta exceção em vez de encerrar de forma limpa.

#### 3.5.3 Ferramentas dinâmicas

Ferramentas em frameworks de agente são tipicamente funções Python decoradas. As desta plataforma vêm do banco como JSON Schema. A tradução:

1. `input_schema` → modelo Pydantic gerado em tempo de execução
2. Modelo Pydantic → `StructuredTool` com `args_schema`, cuja corrotina encapsula `(tool, run_id)` e invoca o `ToolExecutor`
3. Lista de `StructuredTool` vinculada ao chat model

Modelos gerados são cacheados por `(tool_id, updated_at)`. Regeneração a cada execução representa desperdício mensurável em agentes de cadência alta.

#### 3.5.4 Delegação

Cada subagente configurado (§4.3) é exposto ao coordenador como a ferramenta `delegate_to_<alias>`, de schema `{task: str}`. Ao ser invocada:

- O subagente executa como sub-grafo com **estado de mensagens isolado**. Apenas a `task` entra; apenas o resultado final retorna. O isolamento de contexto é a razão de ser da delegação — sem ele, o custo é duplicado sem ganho.
- Os passos do subagente são gravados com `parent_step_id` preenchido, e renderizados como bloco recolhível (§6.4).
- A profundidade máxima é 1: subagentes não delegam. Validado no cadastro.

#### 3.5.5 Checkpoint

`langgraph-checkpoint-postgres` persiste o estado do grafo a cada passo, em tabelas próprias. Distingue-se de `run_steps`:

| | `run_steps` | Checkpointer |
| --- | --- | --- |
| Finalidade | Auditoria e interface | Retomada de execução |
| Formato | Estável, definido nesta especificação | Interno da biblioteca |
| Retenção | Permanente | Purgado ao término da execução |

Não são redundantes: um é apresentação, o outro é mecânica. Acoplar a interface ao formato do checkpointer criaria dependência de um contrato interno de terceiros.

#### 3.5.6 Tradução de eventos

`run_executor` consome o stream de eventos do grafo e o traduz para `AgentEvent` de domínio, que originam `run_steps` e mensagens SSE. Esta função é escrita manualmente e constitui o ponto de contato entre o framework e o restante do sistema.

### 3.6 Agendamento

**Contexto.** O Celery Beat lê um schedule estático de configuração. Os agendamentos desta plataforma são criados em tempo de execução pela interface.

**Decisão** (D7). O Beat possui uma única entrada fixa: a task `tick`, a cada 60 segundos, com duas responsabilidades.

**a) Disparo de agendamentos vencidos**

1. Seleciona gatilhos `type='cron' AND enabled AND next_run_at <= now()` com `FOR UPDATE SKIP LOCKED`
2. Cria uma execução e enfileira `execute_run` para cada
3. Recalcula `next_run_at` com `croniter` **a partir do horário agendado**, não de `now()`, para que o agendamento não derive ao longo do tempo

**b) Varredura de execuções órfãs**

Execuções em `running` há mais de 2× `RUN_SOFT_TIME_LIMIT` são marcadas `failed` com motivo `worker_lost`. Sem esta varredura, um worker encerrado abruptamente deixa execuções permanentemente em `running` (P3).

As duas responsabilidades compartilham cadência e transação de varredura; separá-las duplicaria configuração sem ganho.

**Casos tratados no cálculo** (cobertos por teste — §7.1):

| Caso | Comportamento esperado |
| --- | --- |
| Timezone | A expressão é avaliada no timezone do gatilho. `America/Sao_Paulo` às 08:00 significa 08:00 local |
| Atraso prolongado | Após 3 horas de indisponibilidade, um agendamento horário dispara uma vez, não três. `next_run_at` avança para a próxima ocorrência futura e o salto é registrado |
| Horário de verão | Horários inexistentes na transição são ignorados; horários duplicados disparam uma única vez |

---

## 4. Modelo de dados

### 4.1 Convenções

| Aspecto | Convenção |
| --- | --- |
| Identificadores | UUIDv7 em todas as tabelas — ordenável por tempo |
| Timestamps | `TIMESTAMPTZ`, sempre em UTC; conversão apenas na camada de apresentação |
| Exclusão lógica | Não utilizada. Exclusão de recurso em uso é bloqueada por chave estrangeira; a interface oferece desativação |
| Nomenclatura | Tabelas no plural, colunas em `snake_case`, enums como tipos nativos do Postgres |
| Erros da API | `{"error": {"code": "…", "message": "…", "details": {…}}}`, com `code` estável |
| Paginação | Cursor sobre `(created_at, id)`; `limit` padrão 50, máximo 200 |

### 4.2 Ferramentas

Uma ferramenta é uma capacidade declarada em dados e exposta ao agente. A plataforma suporta **tipos** de ferramenta, discriminados por `kind`, com configuração específica em `config`.

```sql
CREATE TYPE tool_kind AS ENUM ('http', 'transform');

CREATE TABLE tools (
  id           UUID PRIMARY KEY,
  kind         tool_kind NOT NULL,
  name         TEXT NOT NULL UNIQUE,   -- ^[a-z0-9_]{1,64}$
  description  TEXT NOT NULL,
  input_schema JSONB NOT NULL,         -- JSON Schema, enviado ao modelo
  config       JSONB NOT NULL,         -- validado por kind (§4.2.2, §4.2.3)
  enabled      BOOLEAN NOT NULL DEFAULT true,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

**Racional do discriminador** (D17). Os campos comuns a todo tipo — identidade, descrição, contrato de entrada, estado — são colunas de primeira classe; o que varia por tipo vive em `config`, com schema Pydantic próprio por `kind`. A alternativa (colunas achatadas de HTTP, anuláveis para os demais tipos) degrada a cada tipo novo e força migração com dados em produção.

A tabela cobre apenas ferramentas **cadastradas pelo usuário**. As ferramentas sintéticas — `search_knowledge_base` (§5.4.2) e `delegate_to_<alias>` (§3.5.4) — são construídas pelo runtime a partir das bases e subagentes associados ao agente, e não são persistidas.

#### 4.2.1 Campos comuns

**`description`** é o texto que o modelo lê para decidir se invoca a ferramenta, e o principal determinante da qualidade do resultado. A interface orienta a descrever *quando usar*, não apenas o que faz: "Consulta o status de um pedido. Use quando o usuário mencionar número de pedido ou perguntar sobre entrega" produz resultado substancialmente melhor que "Consulta pedidos".

**`input_schema`** é validado no cadastro: deve ser `type: object`, com `properties` e `required`. É consumido diretamente na definição de ferramenta enviada ao modelo.

#### 4.2.2 Tipo `http`

Chamada HTTP a um serviço externo.

```jsonc
{
  "method": "GET",                       // GET|POST|PUT|PATCH|DELETE
  "url_template": "https://api.exemplo.com/orders/{order_id}",
  "headers": {},
  "body_template": null,                 // null em GET e DELETE
  "auth": {
    "type": "bearer",                    // none | bearer | header | query
    "secret_env": "TOOL_SECRET_EXEMPLO", // nome da variável, nunca o segredo
    "param": null                        // nome do header ou query param
  },
  "response_path": "data.items",         // expressão JMESPath, opcional
  "timeout_seconds": 30
}
```

**Templating.** `url_template`, `headers` e `body_template` aceitam `{placeholder}`, resolvido a partir do input validado. A substituição ocorre em valores, nunca em estrutura: o input não pode introduzir headers nem alterar o método. Valores interpolados em `url_template` recebem percent-encoding.

**`response_path`** reduz a resposta antes de devolvê-la ao agente, economizando contexto. Cobre projeção; computação entre registros é atribuição do tipo `transform`.

> **Sintaxe de template.** Ferramentas usam chave simples (`{param}`), seguindo a convenção de path parameter do OpenAPI. Gatilhos usam chave dupla (`{{ payload.campo }}`, §4.4) para evitar colisão com JSON literal. A diferença é deliberada.

Restrições de rede e segurança em §7.3.1.

#### 4.2.3 Tipo `transform`

Transformação determinística de dados por expressão, sem chamada externa e sem execução de código (D16).

```jsonc
{
  "expression": "data[?status == 'atrasado'] | {total: length(@), valor: sum(@[].valor)}",
  "max_output_bytes": 262144
}
```

**Contexto de avaliação.** A expressão é avaliada contra um documento `{"data": <origem>}`, onde a origem vem do input da chamada.

**`input_schema` é fixo** para este tipo, gerado pela plataforma:

```jsonc
{
  "type": "object",
  "properties": {
    "source_step": { "type": "integer",
                     "description": "ordinal do passo cujo resultado transformar" },
    "data":        { "description": "dados inline, alternativa a source_step" }
  }
}
```

**Referência a passo anterior — é o que torna a ferramenta útil.** Uma transformação ingênua, em que o agente reescreve os dados no input, não economiza contexto: o volume trafega duas vezes. Como toda saída de ferramenta já é persistida em `run_steps.payload` (§4.6), o agente pode citar o `ordinal` do passo de origem, e os dados nunca retornam ao contexto. O princípio é o mesmo do *programmatic tool calling*: computação sobre dados que o modelo não precisa ler.

**Regras de resolução:**

| Regra | Comportamento |
| --- | --- |
| `source_step` e `data` mutuamente exclusivos | Ambos ou nenhum informado resulta em erro de validação |
| `source_step` restrito à execução corrente | O passo referenciado deve pertencer ao mesmo `run_id`. Referência a outra execução é rejeitada — é uma fronteira de isolamento, não uma conveniência |
| Passo inexistente ou sem payload utilizável | Resultado de erro acionável; o agente pode corrigir o `ordinal` |
| Saída acima de `max_output_bytes` | Truncada, com marcação explícita no resultado |

**Linguagem de expressão: JMESPath.** Não é Turing-completa, não realiza I/O e não importa módulos — a superfície de segurança é nula por construção, o que dispensa isolamento e sustenta a exclusão de §1.3.2.

> **Limitação conhecida.** JMESPath não possui vinculação de variáveis, logo a expressão **não pode ser parametrizada pelo input**. Cada ferramenta `transform` representa uma transformação fixa; o agente escolhe *sobre quais dados* aplicá-la, não *como*. Transformações parametrizadas exigiriam JSONata, cuja adoção fica registrada como evolução possível, não planejada.

Limites de avaliação em §7.3.3.

### 4.3 Agentes

```sql
CREATE TYPE agent_status AS ENUM ('active', 'paused');

CREATE TABLE agents (
  id                     UUID PRIMARY KEY,
  name                   TEXT NOT NULL UNIQUE,
  objective              TEXT NOT NULL,        -- compõe o system prompt
  guidance               TEXT,
  provider               TEXT NOT NULL DEFAULT 'anthropic',
  model                  TEXT NOT NULL DEFAULT 'claude-opus-5',
  provider_params        JSONB NOT NULL DEFAULT '{}',   -- §2.3
  max_iterations         INT NOT NULL DEFAULT 15,
  memory_enabled         BOOLEAN NOT NULL DEFAULT true,
  memory_summary         TEXT,                          -- §5.3
  memory_summary_runs    INT NOT NULL DEFAULT 0,
  memory_updated_at      TIMESTAMPTZ,
  monthly_cost_cap_cents INT,                           -- null = sem teto
  status                 agent_status NOT NULL DEFAULT 'active',
  paused_reason          TEXT,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE agent_tools (
  agent_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  tool_id  UUID NOT NULL REFERENCES tools(id)  ON DELETE RESTRICT,
  PRIMARY KEY (agent_id, tool_id)
);

CREATE TABLE agent_knowledge_bases (
  agent_id          UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  knowledge_base_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE RESTRICT,
  PRIMARY KEY (agent_id, knowledge_base_id)
);

CREATE TABLE agent_subagents (
  coordinator_id UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  subagent_id    UUID NOT NULL REFERENCES agents(id) ON DELETE RESTRICT,
  alias          TEXT NOT NULL,   -- origina delegate_to_<alias>
  task_hint      TEXT NOT NULL,   -- lido pelo coordenador ao decidir delegar
  PRIMARY KEY (coordinator_id, subagent_id),
  UNIQUE (coordinator_id, alias),
  CHECK (coordinator_id <> subagent_id)
);
```

**Restrições de subagentes**, validadas no cadastro:

| Restrição | Racional |
| --- | --- |
| Profundidade máxima 1 | Sem o limite, a expansão de contexto e custo é combinatória e imprevisível (P4) |
| Máximo de 5 subagentes por coordenador | Acima disso, as descrições de delegação dominam o prompt e a qualidade da escolha degrada |
| Ausência de ciclos | O `CHECK` cobre auto-referência; a profundidade 1 torna ciclos impossíveis por construção |

`task_hint` cumpre para a delegação o mesmo papel que `description` cumpre para ferramentas, e merece o mesmo cuidado de redação.

#### 4.3.1 Montagem do system prompt

Concatenação determinística. A ordem é definida pelo cache de prompt:

```
1. objective                            ┐
2. guidance                             ├ estável por agente → ponto de cache
3. descrição das bases anexadas         ┘
────────────────────────────────────────
4. memory_summary                       ┐
5. contexto do gatilho                  ┘ variável por execução
```

Os blocos 1–3 mudam apenas na edição do agente. Posicionar o conteúdo variável depois preserva o prefixo cacheado.

### 4.4 Gatilhos

```sql
CREATE TYPE trigger_type AS ENUM
  ('cron', 'webhook', 'manual', 'agent_completion');

CREATE TABLE triggers (
  id              UUID PRIMARY KEY,
  name            TEXT NOT NULL,
  type            trigger_type NOT NULL,
  agent_id        UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  cron_expression TEXT,          -- obrigatório se type='cron'
  timezone        TEXT,          -- IANA, obrigatório se type='cron'
  webhook_token   TEXT UNIQUE,   -- obrigatório se type='webhook'
  source_agent_id UUID REFERENCES agents(id) ON DELETE CASCADE,
  on_status       run_status[],  -- default {succeeded}
  input_template  TEXT NOT NULL,
  enabled         BOOLEAN NOT NULL DEFAULT true,
  next_run_at     TIMESTAMPTZ,
  last_run_at     TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_triggers_due ON triggers (next_run_at)
  WHERE type = 'cron' AND enabled;
```

Restrições condicionais por tipo são implementadas como `CHECK` no banco e como validação Pydantic na API. O banco é a garantia de integridade; a API é a mensagem de erro legível.

**`input_template`** transforma o payload do gatilho no input do agente:

```
Novo pedido recebido: {{ payload.order_id }}, cliente {{ payload.customer.name }}.
Verifique o status e notifique em caso de atraso.
```

Placeholder ausente resolve para string vazia, com aviso registrado na execução. Interromper a execução por um campo opcional ausente é pior que prosseguir com contexto reduzido.

**`webhook_token`** é gerado pelo sistema (32 bytes, urlsafe) e nunca escolhido pelo usuário. O endpoint é `POST /hooks/{token}`; o token constitui a autenticação e precisa ser imprevisível.

### 4.5 Conhecimento

```sql
CREATE TABLE knowledge_bases (
  id                 UUID PRIMARY KEY,
  name               TEXT NOT NULL UNIQUE,
  description        TEXT NOT NULL,   -- lido pelo agente ao decidir buscar
  embedding_provider TEXT NOT NULL,   -- fastembed | openai
  embedding_model    TEXT NOT NULL,
  embedding_dim      INT  NOT NULL,   -- 384 | 768 | 1536
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TYPE document_status AS ENUM ('pending','processing','ready','failed');

CREATE TABLE documents (
  id                UUID PRIMARY KEY,
  knowledge_base_id UUID NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
  filename          TEXT NOT NULL,
  content_type      TEXT NOT NULL,
  size_bytes        BIGINT NOT NULL,
  storage_path      TEXT NOT NULL,
  status            document_status NOT NULL DEFAULT 'pending',
  error             TEXT,
  chunk_count       INT NOT NULL DEFAULT 0,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Uma tabela por dimensão suportada. pgvector exige dimensão fixa por coluna
-- para construir índice HNSW. Estrutura idêntica, variando apenas VECTOR(n);
-- as três são geradas por template na migração.
CREATE TABLE chunks_384 (
  id          UUID PRIMARY KEY,
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ordinal     INT NOT NULL,
  content     TEXT NOT NULL,
  token_count INT NOT NULL,
  embedding   VECTOR(384) NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (document_id, ordinal)
);
CREATE INDEX idx_chunks_384_embedding ON chunks_384
  USING hnsw (embedding vector_cosine_ops);

-- idem para chunks_768 e chunks_1536
```

**Modelo de embedding por base** (D10). Permite coexistência de uma base local e privada com `fastembed` e outra de alta precisão com OpenAI. O custo é a dimensão variável, resolvido por uma tabela por dimensão; um `ChunkRepository` resolve a tabela a partir de `embedding_dim`.

**Restrição.** Todas as bases anexadas a um mesmo agente devem usar o mesmo modelo de embedding, validado no momento da associação. Distâncias de cosseno produzidas por modelos distintos não são grandezas comparáveis; sem esta restrição, uma busca multi-base produziria ranking arbitrário com aparência de correção.

**Padrão da plataforma.** `fastembed` com `intfloat/multilingual-e5-small`, 384 dimensões — escolhido em vez de `bge-small-en` porque o conteúdo esperado é majoritariamente em português.

**Troca de modelo.** Invalida todos os vetores da base e exige reprocessamento dos documentos. A interface trata a operação como destrutiva, com confirmação explícita.

### 4.6 Execuções

```sql
CREATE TYPE run_status AS ENUM
  ('pending','running','succeeded','failed','exhausted','cancelled');

CREATE TABLE runs (
  id                UUID PRIMARY KEY,
  agent_id          UUID NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
  trigger_id        UUID REFERENCES triggers(id) ON DELETE SET NULL,
  parent_run_id     UUID REFERENCES runs(id) ON DELETE SET NULL,   -- §5.2.1
  chain_depth       INT NOT NULL DEFAULT 0,
  status            run_status NOT NULL DEFAULT 'pending',
  input             TEXT NOT NULL,
  output            TEXT,
  error             TEXT,
  idempotency_key   TEXT,
  iterations        INT NOT NULL DEFAULT 0,
  input_tokens      INT NOT NULL DEFAULT 0,
  output_tokens     INT NOT NULL DEFAULT 0,
  cache_read_tokens INT NOT NULL DEFAULT 0,
  cost_cents        NUMERIC(12,4) NOT NULL DEFAULT 0,
  started_at        TIMESTAMPTZ,
  finished_at       TIMESTAMPTZ,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX idx_runs_idempotency
  ON runs (trigger_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;

CREATE INDEX idx_runs_agent_created ON runs (agent_id, created_at DESC);

CREATE TYPE step_type AS ENUM
  ('thinking','text','tool_call','tool_result','retrieval',
   'delegation','delegation_result','error');

CREATE TABLE run_steps (
  id             UUID PRIMARY KEY,
  run_id         UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  parent_step_id UUID REFERENCES run_steps(id) ON DELETE CASCADE,
  ordinal        INT NOT NULL,
  iteration      INT NOT NULL,
  type           step_type NOT NULL,
  payload        JSONB NOT NULL,
  duration_ms    INT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (run_id, ordinal)
);
```

**Formato de `payload` por tipo:**

| `type` | Estrutura |
| --- | --- |
| `thinking` | `{"text": "…"}` |
| `text` | `{"text": "…"}` |
| `tool_call` | `{"tool_name": "…", "tool_use_id": "…", "input": {…}}` |
| `tool_result` | `{"tool_use_id": "…", "is_error": bool, "content": "…", "status_code": 200}` |
| `retrieval` | `{"query": "…", "hits": [{"document": "…", "score": 0.82, "excerpt": "…"}]}` |
| `delegation` | `{"alias": "…", "subagent_id": "…", "task": "…"}` |
| `delegation_result` | `{"alias": "…", "output": "…", "steps": 7, "cost_cents": 1.4}` |
| `error` | `{"kind": "…", "message": "…", "retryable": bool}` |

---

## 5. Comportamento do sistema

### 5.1 Ciclo de vida da execução

```
gatilho dispara → cria run (pending) → enfileira execute_run
                          ↓
   worker: monta contexto → grafo → traduz eventos → finaliza
                          ↓
        cada evento → Redis pub/sub → api → SSE → interface
```

```python
async def execute_run(run_id: UUID) -> None:
    run   = await repo.get_run(run_id)
    agent = await repo.get_agent(run.agent_id)

    if agent.status == "paused":
        return await finish(run, "failed", error="agent_paused")
    if run.chain_depth >= settings.MAX_CHAIN_DEPTH:
        return await finish(run, "failed", error="chain_depth_exceeded")

    await mark_running(run)

    system  = build_system_prompt(agent, memory=agent.memory_summary)
    runtime = agent_runtime.for_agent(agent, system=system)

    try:
        async for event in runtime.stream(run.input, run_id=run.id):
            await persist_step(run, event)
            await publish(run.id, event)
            await accumulate_usage(run, event.usage)

            if await cost_cap_exceeded(agent):
                await runtime.cancel()
                await pause_agent(agent, reason="monthly_cost_cap")
                return await finish(run, "failed", error="cost_cap_reached")

    except IterationLimitExceeded:
        return await finish(run, "exhausted")
    except ProviderRefusal:
        return await finish(run, "failed", error="refusal")

    await finish(run, "succeeded", output=runtime.final_output)

    if agent.memory_enabled:
        await queue.enqueue("update_agent_memory", agent.id, run.id)
    await queue.enqueue("fire_completion_triggers", run.id)
```

**Invariantes:**

| # | Invariante |
| --- | --- |
| I1 | `ToolExecutor` nunca propaga exceção; falhas retornam como resultado de ferramenta marcado como erro (P3) |
| I2 | Nenhum tipo do LangGraph atravessa `runtime.stream()`; apenas `AgentEvent` de domínio (D4) |
| I3 | O bloco `finally` garante estado terminal; nenhuma execução permanece em `running` (P3) |
| I4 | Trabalho pós-execução — memória e encadeamento — é assíncrono e não integra o caminho crítico |

### 5.2 Composição

| | Encadeamento (§5.2.1) | Delegação (§5.2.2) |
| --- | --- | --- |
| Unidade | Execuções distintas | Execução única |
| Contexto | Não compartilhado; transfere apenas o output | Isolado por subagente; transfere apenas a task |
| Rastreamento | `parent_run_id` | `parent_step_id` |
| Custo | Contabilizado por execução | Somado à execução do coordenador |
| Governança | Cada agente respeita o próprio teto | Teto do coordenador cobre o conjunto |
| Aplicação | Etapas de pipeline, possivelmente distantes no tempo | Subtarefas de uma mesma decisão |

#### 5.2.1 Encadeamento entre agentes

Ao término de uma execução, `fire_completion_triggers` seleciona gatilhos com `type='agent_completion'`, `source_agent_id` correspondente e `on_status` contendo o status final, enfileirando uma execução para cada. O `input_template` acessa a execução de origem:

```
O agente anterior concluiu com: {{ source.output }}
Execução de origem: {{ source.run_id }} — status {{ source.status }}
```

**Guardas de ciclo** (P4):

| Mecanismo | Comportamento |
| --- | --- |
| `runs.chain_depth` | Incrementado a cada elo. Ao atingir `MAX_CHAIN_DEPTH`, o encadeamento cessa e a execução registra `chain_depth_exceeded` |
| `runs.parent_run_id` | Forma a cadeia auditável de ponta a ponta |
| Detecção no cadastro | Ao salvar um gatilho `agent_completion`, o grafo de encadeamentos é percorrido; ciclos geram aviso, não bloqueio |
| Teto de custo | O limite mensal do agente (§5.5) atua como barreira final |

O aviso em vez de bloqueio é deliberado: um agente que reprocessa até a validação passar é um ciclo intencional e legítimo. O requisito é que nenhum ciclo exista sem teto.

#### 5.2.2 Delegação a subagentes

Detalhada em §3.5.4. Diferencia-se do encadeamento por ocorrer dentro de uma execução, com isolamento de contexto e custo consolidado no coordenador.

### 5.3 Memória

Cada agente mantém um sumário acumulado em `agents.memory_summary`, atualizado ao término de cada execução bem-sucedida (D9).

```
execução termina (succeeded) → enfileira update_agent_memory → retorna
                                        ↓ (task independente)
      modelo econômico lê (sumário atual + input/output) → novo sumário
                                        ↓
                    UPDATE agents SET memory_summary = …
```

| Aspecto | Definição |
| --- | --- |
| Modelo | `claude-haiku-4-5`, `effort` baixo — a tarefa é compressão, não raciocínio |
| Elegibilidade | Apenas execuções `succeeded`. Registrar falhas ruidosas degrada execuções subsequentes |
| Tamanho | Teto de 2000 caracteres, instruído no prompt e truncado na gravação |
| Concorrência | `UPDATE … WHERE memory_summary_runs = :expected` (bloqueio otimista). Em conflito, a task reenfileira |
| Custo | Atribuído à execução de origem, somado a `runs.cost_cents` posteriormente. Mantém a agregação mensal correta sem tabela adicional |
| Falha | Não fatal. Duas tentativas; esgotadas, preserva o sumário anterior e registra `WARNING` (P3) |
| Reinicialização | `PATCH /agents/{id}` com `memory_summary: null` |

**Conteúdo solicitado ao sumarizador:** fatos estáveis sobre o domínio, preferências observadas, e falhas anteriores com sua resolução. Narrativa cronológica é explicitamente desencorajada — envelhece mal e consome o orçamento de caracteres.

A estratégia é encapsulada pelo protocolo `MemoryBuilder`. Substituí-la — por concatenação ou por extração de fatos vetorizados — é uma implementação adicional.

### 5.4 Ingestão e busca

#### 5.4.1 Pipeline de ingestão

Task `ingest_document(document_id)`, disparada pelo upload:

1. `status = processing`
2. Extração de texto por tipo: `.txt`/`.md` diretos; `.pdf` via `pypdf`; `.docx` via `python-docx`. Tipo não suportado resulta em `failed` com mensagem explícita
3. Chunking com `RecursiveCharacterTextSplitter`, separadores (`\n\n`, `\n`, `. `, ` `), alvo de 512 tokens e 64 de sobreposição. A sobreposição preserva o sentido de frases divididas na fronteira
4. Embedding em lotes de 32, pelo `Embedder` configurado na base (§4.5)
5. Gravação em `chunks_<dim>` numa transação; atualização de `chunk_count` e `status = ready`
6. Falha em qualquer etapa resulta em `failed` com o erro registrado; reprocessamento é reenvio

**Limites:** 20 MiB por arquivo, 200 documentos por base.

#### 5.4.2 Busca semântica

Exposta ao agente como a ferramenta `search_knowledge_base(query)`, disponível apenas quando há bases anexadas (D8). A `description` enumera as bases e suas descrições.

A tabela é resolvida pelo `embedding_dim` das bases consultadas; a restrição de §4.5 garante que a busca nunca precise unir dimensões distintas.

```sql
-- <dim> resolvido na montagem da query, nunca a partir de entrada do usuário
SELECT c.content, c.document_id, d.filename,
       1 - (c.embedding <=> :query_vector) AS score
FROM chunks_<dim> c
JOIN documents d ON d.id = c.document_id
WHERE d.knowledge_base_id = ANY(:kb_ids)
  AND d.status = 'ready'
ORDER BY c.embedding <=> :query_vector
LIMIT :k;
```

`k = 5`, com score mínimo de `0.3`. O resultado inclui o nome do documento — sem a origem, o agente não pode citar a fonte.

> **Prefixos E5.** Os modelos da família E5 exigem `query: ` na consulta e `passage: ` no chunk. A omissão degrada a qualidade silenciosamente e é o erro mais comum com esses modelos. Coberto por teste (§7.1).

### 5.5 Custo e governança

**Cálculo.** Tabela de preços por modelo em `domain/pricing.py`, em centavos por milhão de tokens:

```
custo = (entrada × taxa_entrada
       + leitura_cache × taxa_entrada × 0.1
       + saída × taxa_saída) / 1.000.000
```

Acumulado por execução a cada iteração e agregado por agente e mês.

**Governança** (P4):

| Limiar | Ação |
| --- | --- |
| 80% do teto | Aviso registrado na execução e destacado no painel |
| 100% do teto | Agente passa a `paused` com `paused_reason = 'monthly_cost_cap'`; novas execuções são recusadas com `agent_paused` |

A retomada é manual, via `POST /agents/{id}/resume`. Retomada automática mensal ocultaria um agente em loop. O teto é por agente: um agente descontrolado não afeta os demais.

### 5.6 Tratamento de erros

| Situação | Tratamento |
| --- | --- |
| Ferramenta HTTP falhou — 5xx, timeout, JSON inválido, resposta excessiva | Não interrompe a execução. Retorna como resultado de erro com mensagem acionável; o agente adapta-se ou reporta (I1) |
| `transform` referenciou passo inexistente, de outra execução, ou expressão falhou em tempo de avaliação | Idem — resultado de erro descrevendo a causa. O agente tipicamente corrige o `ordinal` ou recorre a dados inline |
| Ferramenta bloqueada pela guarda de SSRF | Idem, com mensagem explícita e log em `WARNING` — pode indicar cadastro malicioso |
| Input divergente de `input_schema` | Resultado de erro com o detalhe da validação. O modelo tipicamente corrige na iteração seguinte |
| Subagente falhou ou esgotou iterações | O nó `delegate` retorna o erro ou o resultado parcial ao coordenador, que decide o curso. Não derruba a execução |
| Erro transitório do provedor — 429, 5xx | Retentativa do SDK; acima disso, Celery reagenda com `retry_backoff` e `retry_jitter`, `max_retries=3` |
| Recusa do provedor | Execução `failed` com o motivo. Não retentar — é determinístico |
| `max_iterations` atingido | Status `exhausted`, distinto de `failed` |
| Webhook reenviado | Índice único de idempotência; retorna a execução existente com 200 |
| `RUN_SOFT_TIME_LIMIT` excedido | `SoftTimeLimitExceeded` capturado; execução marcada `failed` com o motivo |
| Worker encerrado abruptamente | Varredura da task `tick` (§3.6b) marca `failed` com `worker_lost` |
| `chain_depth` no limite | O encadeamento cessa; a execução registra `chain_depth_exceeded`. Não é falha da execução atual |
| Encadeamento para agente pausado | A execução encadeada é criada em `failed` com `agent_paused`, para que a cadeia permaneça visível |
| Atualização de memória falhou | Não afeta a execução, já concluída. Duas tentativas; esgotadas, preserva o sumário anterior |
| Conflito de atualização de memória | Bloqueio otimista; a task perdedora reenfileira |
| `provider_param` incompatível | Rejeitado na validação do agente, não em execução |

---

## 6. Interfaces

### 6.1 API HTTP

Prefixo `/api/v1`. O serviço `web` consome via route handlers; nada é invocado diretamente do navegador.

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` `POST` | `/tools` | Listar e criar |
| `GET` `PATCH` `DELETE` | `/tools/{id}` | Detalhe, edição, exclusão |
| `POST` | `/tools/{id}/test` | Executa a ferramenta com input de teste, sem agente |
| `GET` `POST` | `/agents` | Listar e criar |
| `GET` `PATCH` `DELETE` | `/agents/{id}` | Detalhe, edição, exclusão |
| `GET` `PUT` | `/agents/{id}/subagents` | Lê e substitui a lista de subagentes |
| `POST` | `/agents/{id}/run` | Execução manual |
| `POST` | `/agents/{id}/resume` | Sai de `paused` |
| `GET` `POST` | `/triggers` | Listar e criar |
| `GET` `PATCH` `DELETE` | `/triggers/{id}` | Detalhe, edição, exclusão |
| `POST` | `/triggers/{id}/fire` | Dispara imediatamente |
| `GET` `POST` | `/knowledge-bases` | Listar e criar |
| `POST` | `/knowledge-bases/{id}/documents` | Upload multipart; enfileira ingestão |
| `GET` | `/knowledge-bases/{id}/search` | Busca semântica — depuração |
| `GET` | `/runs` | Filtros: `agent_id`, `status`, `from`, `to` |
| `GET` | `/runs/{id}` | Execução com todos os passos |
| `GET` | `/runs/{id}/events` | Stream SSE (§6.2) |
| `GET` | `/runs/{id}/chain` | Cadeia de encadeamento completa |
| `POST` | `/runs/{id}/cancel` | Revoga a task |
| `GET` | `/providers` | Registro de capacidades por provedor (§2.3) |
| `GET` | `/health` | Liveness com verificação de Postgres e Redis |
| `POST` | `/hooks/{token}` | Ingress de webhook — fora do prefixo `/api/v1` |

### 6.2 Eventos SSE

`GET /runs/{id}/events` assina o canal Redis `run:{id}:events`. Ao conectar, envia os passos já persistidos antes de entrar no stream ao vivo, garantindo consistência para clientes que conectam tarde.

```
event: step
data: {"ordinal":3,"iteration":1,"type":"tool_call","payload":{…},"duration_ms":812}

event: status
data: {"status":"running","iterations":2}

event: done
data: {"status":"succeeded","cost_cents":4.21,"duration_ms":18400}
```

Heartbeat (`: ping`) a cada 15 segundos, para que proxies não encerrem a conexão.

### 6.3 Ingress de webhook

`POST /hooks/{token}` aceita qualquer JSON.

1. Resolve o gatilho pelo token; 404 se inexistente ou desabilitado
2. Determina a chave de idempotência: header `Idempotency-Key` ou SHA-256 do corpo
3. `INSERT … ON CONFLICT DO NOTHING` em `runs`. Em conflito, retorna 200 com a execução existente — reenvio não é erro
4. Enfileira e responde `202 Accepted` com `{"run_id": "…"}`

A resposta é imediata; o emissor não aguarda a execução. Limite de corpo: 1 MiB.

### 6.4 Painel

Next.js App Router. Server Components por padrão; Client Components apenas onde há interatividade.

| Rota | Conteúdo |
| --- | --- |
| `/` | Execuções recentes, agentes ativos, custo do mês, agentes pausados em destaque |
| `/tools` | Lista com o `kind` de cada ferramenta; formulário sensível ao tipo — URL, headers e auth para `http`, editor de expressão com validação para `transform` — e ação **Testar**, que exibe o resultado bruto |
| `/agents` | Lista e formulário com objetivo, orientação, provedor e modelo, ferramentas, bases, subagentes e teto de custo |
| `/agents/{id}` | Detalhe, histórico, custo acumulado, execução manual |
| `/triggers` | Lista com próxima execução; formulário com preview das próximas 5 ocorrências; URL de webhook copiável; visualização da cadeia |
| `/knowledge-bases` | Lista, upload com progresso, status de ingestão por documento, busca de depuração |
| `/runs/{id}` | Timeline em tempo real: passos como cartões, chamadas de ferramenta expansíveis com request e response, trechos recuperados com score, delegações como blocos recolhíveis, tokens e custo no rodapé |

O preview de ocorrências do cron elimina a classe mais comum de erro de cadastro. O formulário de agente é sensível ao provedor selecionado, consultando `/providers` (§2.3).

### 6.5 Semeadura

`make seed` popula um ambiente demonstrável sem configuração (CA2):

- Ferramenta `http` `get_weather`, sobre API pública sem chave
- Ferramenta `transform` que agrega o resultado da anterior, demonstrando `source_step`
- Base de conhecimento com dois documentos curtos
- Agente "Assistente de Operações", com a ferramenta e a base anexadas
- Agente coordenador com um subagente, demonstrando delegação
- Gatilho cron diário, desabilitado, para exibir a configuração sem consumo

---

## 7. Qualidade

### 7.1 Estratégia de testes

Nenhum teste consome a API de um provedor (CA5). O isolamento ocorre em duas alturas:

- **Testes de grafo** usam `FakeChatModel`, um `BaseChatModel` com respostas roteirizadas a partir de fixtures. O grafo real executa; apenas o modelo é substituído.
- **Testes de serviço** usam `FakeAgentRuntime`, que implementa o protocolo e emite `AgentEvent`. O grafo não é construído.

A segunda camada só é possível porque `graph/` é confinado (D4). Sem essa fronteira, todo teste de serviço carregaria o framework.

| Alvo | Abordagem | Casos essenciais |
| --- | --- | --- |
| Grafo | `FakeChatModel` | Resposta direta; uma ferramenta; ferramentas em paralelo; erro seguido de recuperação; `max_iterations`; recusa |
| `run_executor` | `FakeAgentRuntime` | Tradução para `run_steps`; corte por teto de custo no meio do stream; estado terminal garantido sob exceção |
| Delegação | `FakeChatModel` + integração | Isolamento de contexto; `parent_step_id`; falha do subagente não derruba a execução; profundidade 1 rejeitada |
| Encadeamento | Integração | Disparo apenas nos status configurados; `parent_run_id` e `chain_depth`; corte em `MAX_CHAIN_DEPTH`; ciclo A→B→A termina |
| Ferramentas dinâmicas | Unitário | JSON Schema → `StructuredTool`; schema inválido rejeitado; cache invalidado por `updated_at`; `config` validado pelo schema do `kind` correspondente |
| Ferramenta `transform` | Unitário + integração | Resolução por `source_step` e por `data` inline; exclusividade entre os dois; `source_step` de outra execução rejeitado; passo inexistente retorna erro acionável; truncamento em `max_output_bytes`; timeout de expressão patológica; expressão inválida rejeitada no cadastro |
| Guarda de SSRF | Unitário, sem rede | `169.254.169.254`; `localhost`; DNS resolvendo para IP privado; redirecionamento para IP privado; loopback IPv6 |
| Templating | Unitário | Placeholder ausente; tentativa de injeção de header; encoding de URL |
| Agendamento | `Clock` injetável | Timezone; atraso prolongado sem disparo múltiplo; ambas as transições de DST |
| Idempotência | Integração | Mesma chave duas vezes produz uma execução; chaves distintas produzem duas |
| Agnosticismo | Unitário | A mesma ferramenta produz chamada válida em ambos os provedores; `provider_params` incompatível é rejeitado |
| Ingestão e busca | Integração | Sobreposição preservando frases; prefixos E5; corte por score; roteamento entre `chunks_384` e `chunks_1536`; base com modelo divergente rejeitada |
| Memória | `FakeChatModel` + integração | Apenas `succeeded` dispara; truncamento; bloqueio otimista; falha preserva o sumário anterior |
| Custo | Unitário | Acumulação com leitura de cache; custo de memória atribuído à origem; aviso e pausa |
| Frontend | Playwright | Criar agente, disparar, observar a timeline atualizar |

**Meta de cobertura:** `domain/` e `services/` acima de 85%. `adapters/`, `graph/` e `api/` sem meta, cobertos por integração.

### 7.2 Observabilidade

- **Logs estruturados** em JSON via `structlog`, com `run_id`, `agent_id`, `trigger_id` e `parent_run_id` em todo o caminho de execução
- **`/health`** verifica Postgres e Redis, não apenas a vitalidade do processo
- **Langfuse self-hosted** recebe o trace de cada execução via callback handler (D12)

O Langfuse cobre necessidade distinta da timeline: comparação entre execuções — latência por nó, custo por agente ao longo do tempo, diferença de prompt entre execuções boas e ruins. A timeline responde "o que ocorreu nesta execução"; o Langfuse responde "por que as execuções pioraram".

É opcional por construção: sem as chaves configuradas, o callback não é registrado.

**Métricas Prometheus não integram a v1.** Painel e Langfuse cobrem a necessidade.

### 7.3 Segurança

#### 7.3.1 Guarda de SSRF

Ferramentas HTTP definidas pelo usuário constituem vetor direto de SSRF — o caso canônico é o metadata service de provedores de nuvem. O `HttpToolExecutor` aplica, antes de cada requisição **e de cada redirecionamento**:

1. Esquema restrito a `https` (`http` permitido apenas com `TOOL_ALLOW_PRIVATE_IPS=true`, para desenvolvimento local)
2. Resolução do hostname e rejeição se **qualquer** endereço retornado for privado, loopback, link-local, multicast ou reservado — `10/8`, `172.16/12`, `192.168/16`, `127/8`, `169.254/16`, `::1`, `fc00::/7`, `fe80::/10`
3. Conexão ao IP já validado, com header `Host` explícito, fechando a janela de DNS rebinding entre validação e conexão
4. `follow_redirects=False`; respostas `3xx` retornam como resultado, sem serem seguidas
5. Timeout de conexão e leitura; corpo truncado em `TOOL_MAX_RESPONSE_BYTES`

A etapa 3 é a mais frequentemente omitida em implementações: validar o hostname e permitir que o cliente HTTP resolva novamente permite que a segunda consulta retorne endereço distinto.

#### 7.3.2 Gestão de segredos

Segredos de ferramentas residem em variáveis de ambiente com prefixo obrigatório `TOOL_SECRET_` (§3.4). A tabela `tools` armazena apenas o nome da variável; o valor nunca é persistido, retornado pela API ou exibido na interface.

#### 7.3.3 Avaliação de expressões

Ferramentas do tipo `transform` (§4.2.3) não executam código: JMESPath não é Turing-completa, não realiza I/O e não acessa o processo hospedeiro. A superfície de escape é inexistente por construção, o que dispensa isolamento.

Restam riscos de recurso e de escopo, tratados explicitamente:

| Risco | Controle |
| --- | --- |
| Expressão patológica sobre coleção grande (filtros aninhados) consome CPU | Timeout de avaliação de 1 s; excedido, retorna resultado de erro |
| Saída volumosa reinjetada no contexto | Teto `max_output_bytes`, padrão 256 KiB, com truncamento marcado |
| Leitura de dados de outra execução via `source_step` | O passo referenciado deve pertencer ao `run_id` corrente; violação é rejeitada antes da avaliação |
| Expressão inválida cadastrada | Compilada e validada no momento do cadastro, não na primeira execução |

#### 7.3.4 Limites de recurso

| Limite | Valor |
| --- | --- |
| Corpo de webhook | 1 MiB |
| Resposta de ferramenta HTTP | 1 MiB |
| Saída de ferramenta `transform` | 256 KiB |
| Tempo de avaliação de expressão | 1 s |
| Upload de documento | 20 MiB |
| Documentos por base | 200 |
| Iterações por execução | 15 (padrão, configurável por agente) |
| Profundidade de encadeamento | 5 |
| Subagentes por coordenador | 5 |
| Tempo por execução | 600 s |

---

## 8. Plano de entrega

### 8.1 Fases

Cada fase encerra em estado demonstrável. A adoção do LangGraph posiciona o runtime na Fase 1 — não há sentido em construir um loop manual para substituí-lo depois. A delegação, motivo da adoção, fica para a Fase 5: a arquitetura a suporta desde o início, mas a capacidade só é exercitada com o restante em operação.

#### Fase 1 — Esqueleto vertical

Resultado: `docker compose up` sobe a plataforma; pela interface é possível cadastrar uma ferramenta, criar um agente, disparar manualmente e acompanhar a timeline em tempo real.

| # | Entrega |
| --- | --- |
| F1.1 | `docker-compose.yml` com healthchecks e serviço de migração |
| F1.2 | Camadas, protocolos e a fronteira `graph/` |
| F1.3 | Tabelas `tools` (com `kind` + `config`), `agents`, `agent_tools`, `runs`, `run_steps` |
| F1.4 | `ToolExecutor` como despacho por `kind`; implementação `http` com guarda de SSRF (§7.3.1) |
| F1.5 | Grafo de nó único com ferramentas dinâmicas (§3.5.3) |
| F1.6 | Tradução de eventos para `run_steps` e publicação SSE |
| F1.7 | Telas `/tools`, `/agents`, `/runs/{id}` |
| F1.8 | `FakeChatModel`, `FakeAgentRuntime` e testes de grafo e executor |

#### Fase 2 — Gatilhos e composição

Resultado: pipelines de múltiplos agentes montáveis pela interface (CA6).

| # | Entrega |
| --- | --- |
| F2.1 | Task `tick`: agendamento e varredura de órfãs (§3.6) |
| F2.2 | Ingress de webhook com idempotência (§6.3) |
| F2.3 | `POST /triggers/{id}/fire` |
| F2.4 | Gatilho `agent_completion` com `parent_run_id`, `chain_depth` e guardas de ciclo |
| F2.5 | Retentativa com backoff e soft time limit |
| F2.6 | Tela `/triggers` com preview de cron e visualização da cadeia |

#### Fase 3 — Conhecimento e memória

| # | Entrega |
| --- | --- |
| F3.1 | Tabelas de conhecimento com dimensão por base; `chunks_*` e índices HNSW |
| F3.2 | Pipeline de ingestão com `langchain-text-splitters` |
| F3.3 | Embedders `fastembed` e OpenAI sob o mesmo protocolo |
| F3.4 | Ferramenta `search_knowledge_base` e passo `retrieval` na timeline |
| F3.5 | Task `update_agent_memory` com sumário incremental (§5.3) |
| F3.6 | Tela `/knowledge-bases` com busca de depuração |
| F3.7 | Ferramenta `transform`: avaliação JMESPath, resolução por `source_step`, limites de saída e tempo (§4.2.3) |
| F3.8 | Formulário de ferramenta sensível ao `kind`, com validação da expressão no cadastro |

#### Fase 4 — Governança e acabamento

| # | Entrega |
| --- | --- |
| F4.1 | Cálculo de custo multi-provedor |
| F4.2 | Teto mensal com aviso e auto-pausa; `POST /agents/{id}/resume` |
| F4.3 | Endpoint `/providers` e formulário sensível ao provedor |
| F4.4 | Dashboard de execuções e custo |
| F4.5 | Langfuse no compose |
| F4.6 | `make seed` e README |

#### Fase 5 — Multi-agente

| # | Entrega |
| --- | --- |
| F5.1 | Tabela `agent_subagents` com validações de profundidade e teto |
| F5.2 | Nó `delegate` com estado isolado (§3.5.4) |
| F5.3 | Passos aninhados por `parent_step_id` e renderização recolhível |
| F5.4 | Coordenador na semeadura |

### 8.2 Riscos

| Risco | Mitigação |
| --- | --- |
| Guarda de SSRF implementada incorretamente | Testes por vetor (§7.1); validar o IP e conectar ao IP validado |
| API do LangGraph instável entre versões menores | Versão fixada em `uv.lock`; superfície confinada em `graph/`; testes de grafo detectam quebra de contrato |
| Multi-agente eleva custo sem sinalização | Profundidade 1, teto de 5 subagentes, custo consolidado no coordenador sob o mesmo limite mensal |
| Encadeamento forma ciclo infinito | `chain_depth`, aviso no cadastro e teto de custo como barreira final |
| Custo de tokens durante o desenvolvimento | `effort` baixo e modelo econômico em ambiente de desenvolvimento; `FakeChatModel` na maioria dos testes |
| Troca de modelo de embedding invalida vetores | Documentado em §4.5; a operação exige reprocessamento e é tratada como destrutiva na interface |
| Exigir múltiplas contas de provedor eleva o atrito inicial | Apenas `ANTHROPIC_API_KEY` é obrigatória; OpenAI e Langfuse são opcionais |
| Ferramentas mal descritas degradam o agente | A interface orienta a descrever quando usar; a semeadura fornece exemplo bem redigido |
| Escopo das cinco fases pode exceder o previsto | Cada fase é demonstrável isoladamente; encerrar na Fase 2 ainda entrega um produto completo |
