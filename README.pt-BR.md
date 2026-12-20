# enxame

[English](README.md) · **Português (PT-BR)**

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-5A67D8)
![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Plataforma self-hosted e multi-tenant de automação operacional com agentes de IA. Desenhe fluxos multiagentes com o Solution Architect integrado, conecte-os ao WhatsApp, Telegram, Zendesk ou Intercom, audite cada passo em tempo real e limite cada agente com um teto mensal de custo.

Tudo roda na sua própria infraestrutura. O único tráfego que sai dela são as chamadas ao provedor de modelo e às integrações externas de canais e ferramentas que você configurar explicitamente.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dashboard-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/dashboard-light.png" />
    <img alt="Painel mensal do enxame v3 com sidebar de workspaces, faixas de desfecho por agente, tokens, custo versus teto mensal e agente pausado" src="docs/screenshots/dashboard-light.png" width="100%" />
  </picture>
</p>

## Destaques

- **Solution Architect & Blueprints declarativos.** Um arquiteto de IA em tela dividida projeta topologias multiagentes (agentes, subagentes, ferramentas, bases de conhecimento e gatilhos) em um Blueprint YAML ao vivo, com pré-visualização em grafo, provisionamento atômico no Workspace e importação/exportação.
- **Catálogo Oficial de Soluções.** Oito Blueprints prontos para uso cobrindo suporte L1/L2, conciliação fiscal e bancária diária, qualificação SDR inbound, resposta a incidentes SRE on-call, cobrança amigável via PIX, onboarding de RH, recuperação de churn e guardião de marca.
- **Inbox Omnichannel & Modo Piloto.** Conecte WhatsApp, Telegram, Zendesk, Intercom ou canais sandbox com deduplicação de webhooks, streaming SSE em tempo real (Redis pub/sub), áudio e imagem, simulador interativo de canais, handoff humano bidirecional e Modo Piloto (notas internas/rascunhos em vez de resposta direta ao cliente).
- **Ferramentas declarativas + MCP.** Cadastre ferramentas `http` (proteção contra SSRF/DNS rebinding), `transform` (JMESPath determinístico, sem execução de código arbitrário) ou servidores **Model Context Protocol (MCP)**. Credenciais sensíveis de canais e ferramentas são criptografadas em repouso com AES-256-GCM.
- **Orquestração multiagente & Topologia do Enxame.** Combine **delegação** isolada em nível 1 (`delegate_to_<alias>`) com **encadeamento** orientado a eventos (`agent_completion` limitado por `MAX_CHAIN_DEPTH`), visualizados em grafo React Flow + Dagre com painel resumido e foco na vizinhança.
- **Execuções auditáveis, feedback HITL & RAG de ciclo fechado.** Timeline em tempo real via SSE com durações, passos aninhados de subagentes, tokens em cache e custo exato em `Decimal`. Operadores avaliam execuções, registram respostas corrigidas e promovem execuções curadas de volta para uma base de conhecimento com rastreabilidade (`source_run_id`).
- **RAG local-first & memória persistente (LGPD).** Bases de conhecimento com PostgreSQL + `pgvector` e embeddings locais FastEmbed ONNX (sem chave extra; OpenAI opcional). Suporta memória resumida por agente e memória dinâmica por contato com expurgo completo para LGPD.
- **Workspaces multi-tenant, Auth plugável & RBAC.** Workspaces isolados com JWT local, OAuth 2.0 (Google/GitHub), modos opcionais Supabase/Firebase e quatro papéis (`admin`, `builder`, `operator`, `viewer`) aplicados na API e na interface.
- **Teto mensal de custo & auto-pausa.** Alerta em 80% do orçamento (linha em âmbar no painel) e pausa automaticamente o agente em 100% até retomada explícita.
- **Interface bilíngue e adaptativa.** Suporte completo a `en-US` e `pt-BR`, com temas Claro, Escuro e Sistema renderizados no servidor (sem flash ao carregar).

## Tour pela Interface

### Solution Architect (Designer de Blueprints em Tela Dividida)

Descreva um fluxo operacional em linguagem natural à esquerda e veja o Blueprint YAML declarativo compilado ao vivo em um grafo React Flow à direita. Alterne entre **Graph** e **Raw YAML**, exporte o Blueprint ou aplique-o atomicamente no Workspace ativo.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/architect-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/architect-light.png" />
    <img alt="Solution Architect do enxame v3 em tela dividida mostrando a conversa de design à esquerda e o grafo de topologia ao vivo à direita" src="docs/screenshots/architect-light.png" width="100%" />
  </picture>
</p>

### Topologia do Enxame

Exibe todos os gatilhos, agentes, delegações e encadeamentos ativos no Workspace. Arestas contínuas representam **delegação** dentro de uma mesma execução; arestas tracejadas representam **encadeamento** (`agent_completion`) entre execuções distintas (esmaecidas quando desativadas). Inclui **Design with AI**, importação/exportação de Blueprint, painel resumido lateral e foco na vizinhança direta.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/topology-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/topology-light.png" />
    <img alt="Tela de topologia do enxame v3 com botões de importação/exportação de Blueprint, layout em camadas Dagre, arestas de delegação e encadeamento e painel resumido aberto para support-triage" src="docs/screenshots/topology-light.png" width="100%" />
  </picture>
</p>

### Conectores Omnichannel & Modo Sandbox

Conecte canais de WhatsApp, Telegram, Zendesk e Intercom com credenciais criptografadas em AES-256-GCM, cópia rápida da URL de webhook e escolha por canal entre **Modo Piloto** e **Autônomo**. Ative o modo **Sandbox** em qualquer canal para ignorar envios externos enquanto testa fluxos ponta a ponta no **Simulador de Canais** integrado.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/channels-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/channels-light.png" />
    <img alt="Página de canais do enxame v3 mostrando conectores Zendesk, WhatsApp, Telegram e Intercom com Modo Piloto, Autônomo, toggles de Sandbox, cópia de webhook e atalho para o simulador" src="docs/screenshots/channels-light.png" width="100%" />
  </picture>
</p>

### Inbox Omnichannel de Conversas & Modo Piloto

Caixa de entrada em tempo real integrando Zendesk, WhatsApp, Telegram e Intercom com status SSE `Live`, filtro por canal, anexos de áudio/imagem e handoff humano bidirecional. No Modo Piloto, os agentes gravam notas internas privadas ligadas diretamente à execução (`View agent run`) para aprovação rápida ou tomada de controle pelo operador.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/threads-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/threads-light.png" />
    <img alt="Inbox de conversas do enxame v3 com threads de Zendesk, WhatsApp e Telegram, nota interna de Modo Piloto vinculada à execução a3f91c20 e resposta de handoff do operador humano" src="docs/screenshots/threads-light.png" width="100%" />
  </picture>
</p>

### Timeline de Execução, Avaliação HITL & RAG de Ciclo Fechado

Cada execução registra um histórico passo a passo transmitido em tempo real via SSE. Delegações recolhem os passos do subagente abaixo da chamada do coordenador, exibindo alias, contagem de passos e custo próprio. Operadores podem avaliar a resposta com notas de auditoria e clicar em **Promote to Knowledge Base** para realimentar o RAG com resoluções validadas.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/run-timeline-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/run-timeline-light.png" />
    <img alt="Timeline de execução do enxame v3 mostrando avaliação HITL, botão Promote to Knowledge Base, chamadas de ferramenta, delegação runbooks expandida com score de busca e resposta final" src="docs/screenshots/run-timeline-light.png" width="100%" />
  </picture>
</p>

### Catálogo Oficial de Soluções

Explore Blueprints multiagentes canônicos filtrados por área de negócio e implante-os com um clique — ou personalize-os no Solution Architect antes de provisionar.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/templates-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/templates-light.png" />
    <img alt="Catálogo oficial de soluções do enxame v3 com cards de blueprints prontos, filtros por categoria, tempo estimado, integrações e destaque de ROI" src="docs/screenshots/templates-light.png" width="100%" />
  </picture>
</p>

*Screenshots capturados da interface web v3 em build de produção rodando com dados operacionais de demonstração.*

## Stack Tecnológica

| Camada | Tecnologias |
| --- | --- |
| **API & Domínio** | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2 (`asyncpg`), Alembic, `structlog`, `sse-starlette`, PyYAML |
| **Segurança & Auth** | `cryptography` (envelope encryption AES-256-GCM), PyJWT, `bcrypt`, OAuth 2.0 (Google/GitHub), Supabase/Firebase opcional |
| **Runtime de Agentes** | LangGraph, LangChain Core, provedores Anthropic e Google Gemini, JMESPath, Model Context Protocol (MCP) |
| **Fila & Agendamento** | Celery, Redis (broker + pub/sub para SSE de execuções e conversas), Celery Beat (`croniter`) |
| **Banco & RAG** | PostgreSQL 16 + `pgvector`, FastEmbed (ONNX local, padrão), embeddings OpenAI (opcional), `pypdf`, `python-docx` |
| **Interface Web** | Next.js 16 (App Router, proxy BFF standalone), React 19, TypeScript 5, Tailwind CSS 4, shadcn/ui, Radix UI, React Flow (`@xyflow/react`), Dagre |
| **Tracing (opcional)** | Langfuse (perfil Docker Compose) |
| **Testes & Ferramentas** | `pytest`, `respx`, `ruff`, `uv`, Vitest, ESLint |

## Como Começar

Você precisa do Docker com Compose e de uma chave de API — Google ou Anthropic, qualquer uma basta.

```bash
cp .env.example .env      # preencha GOOGLE_API_KEY ou ANTHROPIC_API_KEY
make up                   # constrói e sobe tudo, incluindo as migrações
make seed                 # cadastra um exemplo de cada peça para explorar a plataforma
```

Abra <http://localhost:3000>. A interface funciona em inglês ou português; o seletor fica no rodapé da sidebar e parte da preferência do navegador.

O `make seed` cadastra uma ferramenta de clima (endpoint público Open-Meteo, sem chave), um agente que a utiliza, uma base de conhecimento com um documento, um par coordenador/subagente e um agendamento que nasce **desligado**. Só ative o agendamento quando quiser: um cron batendo num provedor pago é uma conta crescendo sem ninguém olhar — lição que este projeto aprendeu duas vezes.

Para parar: `make down`. Para parar e apagar todos os dados: `docker compose down -v`.

Para subir em servidor doméstico via Portainer (arquivo Compose separado com limites de memória e portas de banco não expostas), veja [`docs/homelab.md`](docs/homelab.md).

## As Peças do Sistema

| Conceito | Papel |
| --- | --- |
| **Workspace** | Fronteira isolada de tenant. Agentes, ferramentas, bases de conhecimento, canais, conversas, memórias de contato e execuções pertencem estritamente a um único Workspace. |
| **Ferramenta** | Capacidade que um agente pode chamar: requisição `http` declarativa, `transform` (JMESPath sobre dados da execução) ou servidor **MCP**. |
| **Agente** | Um objetivo, um modelo e as ferramentas/bases de conhecimento que pode usar. O objetivo vira o system prompt. |
| **Subagente** | Outro agente para o qual um coordenador pode delegar uma tarefa inteira (`delegate_to_<alias>`), rodando em contexto isolado. |
| **Gatilho** | Dispara uma execução automaticamente: agendamento cron, URL de webhook, disparo manual ou conclusão de outro agente (`agent_completion`). |
| **Canal** | Integração externa de mensagens (WhatsApp, Telegram, Zendesk, Intercom ou sandbox) com deduplicação de entrada, envio de respostas e Modo Piloto. |
| **Conversa (Thread)** | Sessão de diálogo persistente entre um contato externo e o Workspace dentro de um Canal — distinta de Execução, que representa uma chamada de agente disparada ali. |
| **Base de conhecimento** | Documentos com busca semântica via `pgvector`. O modelo de embedding é fixado na criação para manter os scores comparáveis. |
| **Execução (Run)** | Uma chamada registrada com timeline passo a passo, duração, custo, avaliação HITL e promoção opcional de volta ao RAG. |
| **Blueprint** | Pacote declarativo YAML/JSON contendo ferramentas, bases, agentes, delegações, gatilhos e canais para templates e importação/exportação. |
| **Solution Architect** | Assistente de IA integrado que transforma requisitos em linguagem natural em rascunhos de Blueprint visualizados em grafo e provisionados atomicamente. |
| **Topologia** | O mapa estático de como gatilhos, agentes, delegações e encadeamentos estão ligados no Workspace ativo. |

## Operando a Plataforma

- **A página inicial é o mês.** Execuções, tokens e custo por agente, com faixas de desfecho e o teto mensal ao lado do gasto.
- **Teto mensal de custo.** Em 80%, o log registra aviso e o painel destaca a linha em âmbar; em 100%, o agente se pausa automaticamente e recusa novas execuções até retomada. Retomar registra uma liberação válida para o mês corrente — o teto volta a valer no mês seguinte.
- **Delegação em nível 1.** Um agente pode ter até cinco subagentes (`delegate_to_<alias>`). Cada subagente roda em contexto isolado (não vê o histórico do coordenador), não pode delegar adiante e falhas retornam como texto ao coordenador sem derrubar a execução. Os custos do subagente são somados à execução do coordenador com a tabela de preço do próprio modelo.
- **Modo Piloto & handoff humano.** Canais em `draft_internal_note` fazem o agente registrar rascunhos como notas internas privadas ligadas ao ID da execução. Operadores acompanham conversas em tempo real, testam no simulador interativo, assumem a conversa (`human`), respondem diretamente ou devolvem ao agente.
- **RAG de ciclo fechado & memória de contato (LGPD).** Execuções curadas podem ser promovidas para uma base de conhecimento preservando `source_run_id`. Memórias por contato (`preference`, `context`, `constraint`) podem ser consultadas, editadas ou totalmente expurgadas para conformidade com a LGPD.
- **Ciclo de vida seguro.** Ferramentas podem ser desligadas sem exclusão; agentes com histórico são arquivados em vez de apagados; execuções ativas podem ser canceladas enquanto `pending` ou `running`.

### Quando Algo Trava

| O que aparece | O que é | O que fazer |
| --- | --- | --- |
| Uma execução fica em `running` | O worker morreu | O `tick` encerra em até vinte minutos como `worker_lost`. Nada a fazer. |
| Um documento fica em `processing` | Mesmo motivo | O `tick` encerra em até uma hora; depois clique em **Ler novamente** no documento. |
| Uma execução diz `agent_paused` | O agente não está ativo | Abra o agente: ele mostra o motivo e oferece o botão para retomar. |
| A execução falha com 404 do provedor | Sua chave não tem acesso ao modelo | No formulário do agente, clique em **Testar este modelo**. Ele consulta o provedor e mostra a resposta. |
| A tela diz que não conseguiu ler a API | O container da API não está rodando | `make logs` |

### Comandos

```text
make up               constrói e sobe tudo
make down             para todos os containers
make logs             acompanha os logs de api e worker
make migrate          roda as migrações isoladamente
make seed             preenche uma instância vazia com exemplos
make check            gate completo: testes unitários, lint, tipos e build (sem servidor)
make check-all        o acima + testes de integração (exige a stack no ar)
```

## Configuração

Tudo fica no `.env`, e o [`.env.example`](.env.example) documenta cada variável e o motivo de seu valor padrão. Principais chaves:

| Variável | Observações |
| --- | --- |
| `GOOGLE_API_KEY` / `ANTHROPIC_API_KEY` | Pelo menos uma. A interface só habilita provedores que tenham chave configurada. |
| `DEFAULT_PROVIDER` / `DEFAULT_MODEL` | Provedor e modelo padrão para novos agentes. |
| `ARCHITECT_PROVIDER` / `ARCHITECT_MODEL` | Override opcional do LLM usado pelo Solution Architect (usa os padrões acima se omitido). |
| `ENCRYPTION_MASTER_KEY` | Chave hex de 32 bytes (`openssl rand -hex 32`) para criptografia AES-256-GCM de segredos de canais e ferramentas. |
| `AUTH_DISABLED` / `AUTH_PROVIDER` | Autenticação vem desligada no dev local (`AUTH_DISABLED=true`). Mude para `false` para exigir login + RBAC em modo `local`, `supabase` ou `firebase` (com chaves OAuth 2.0 opcionais para Google/GitHub). |
| `MAX_CHAIN_DEPTH` | Limite rígido de saltos em encadeamentos `agent_completion`. Evita loops infinitos. |
| `TOOL_ALLOW_PRIVATE_IPS` | Desligado por padrão. Ligar permite que ferramentas HTTP alcancem sua rede interna. |
| `CORS_ORIGINS` | Origens permitidas para chamar a API diretamente pelo navegador. Mantenha restrito. |
| `DEFAULT_EMBEDDING_PROVIDER` / `OPENAI_API_KEY` | `fastembed` local é o padrão e dispensa chave. Preencha `OPENAI_API_KEY` apenas se usar embeddings da OpenAI. |

### Tracing (opcional)

O Langfuse responde a uma pergunta que a timeline isolada não responde: como as execuções se *comparam* ao longo do tempo. Vem desligado por padrão.

```bash
docker compose --profile tracing up -d      # sobe o Langfuse em http://localhost:3001
```

Crie um projeto lá, cole as chaves em `LANGFUSE_PUBLIC_KEY` e `LANGFUSE_SECRET_KEY`, defina `LANGFUSE_HOST=http://langfuse:3000` e reinicie o worker. As três variáveis ou nenhuma: sem o host, o cliente enviaria traces para a nuvem do Langfuse — motivo pelo qual não existe default.

## O Que Este Projeto Ainda Não É

Registrado de forma transparente, porque cada ponto abaixo é uma decisão consciente de escopo:

- **Autenticação desligada por padrão no dev local.** Defina `AUTH_DISABLED=false`, configure `JWT_SECRET` (e credenciais OAuth/Supabase opcionais) e preencha `ENCRYPTION_MASTER_KEY` antes de expor uma instância fora do localhost.
- **URLs de webhook são credenciais portadoras.** A URL do gatilho contém o token; é exibida uma única vez, omitida dos logs e pode ser regenerada (invalidando propositalmente quem usa a antiga).
- **Sem primitiva nativa de pausa no meio de uma tool call.** O human-in-the-loop atual atua via **Modo Piloto** (notas internas/rascunhos) e handoff de conversa para operador, sem suspender uma chamada do LangGraph no meio aguardando aprovação assíncrona.
- **Editar um agente não cria versão.** Execuções antigas são exibidas sob a configuração atual do agente.
- **A delegação para no nível 1.** Subagentes não delegam adiante — validado ao salvar e na execução para manter expansão de contexto e custo previsíveis.

## Desenvolvimento

```text
apps/api/     backend FastAPI, runtime LangGraph, adaptadores MCP e canais, Blueprints, Solution Architect, worker/beat Celery, Alembic
apps/web/     interface Next.js 16, proxy BFF multi-tenant, clientes SSE, grafo de Topologia, split-view do Solution Architect
docs/         specs de design, planos por fase, ADRs, guia homelab e screenshots
```

Código-fonte, comentários e mensagens de commit são escritos em inglês; specs, planos e ADRs em `docs/` estão em português, idioma de trabalho do autor.

`make check` roda o gate offline (testes unitários, Ruff, TypeScript, ESLint e build Next). `make check-all` adiciona os testes de integração com Postgres e Redis, exigindo `make up` antes.

## Licença

Distribuído sob a [Licença MIT](LICENSE).
