# enxame

**English** · [Português (PT-BR)](README.pt-BR.md)

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C)
![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-5A67D8)
![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Self-hosted, multi-tenant operational automation platform with AI agents. Design multi-agent workflows with the built-in Solution Architect, connect them to WhatsApp, Telegram, Zendesk, or Intercom, inspect every step in real time, and bound every agent with a hard monthly cost ceiling.

Everything runs on your own infrastructure. The only traffic that leaves it is the model provider and external channel/tool integrations you explicitly configure.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dashboard-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/dashboard-light.png" />
    <img alt="enxame v3 monthly overview dashboard with workspace sidebar, run outcome strips, tokens, cost versus monthly ceilings, and a paused agent" src="docs/screenshots/dashboard-light.png" width="100%" />
  </picture>
</p>

## Highlights

- **Solution Architect & declarative Blueprints.** A split-view AI architect designs multi-agent topologies (agents, subagents, tools, knowledge bases, and triggers) into a live YAML Blueprint with real-time graph preview, atomic workspace provisioning, and import/export.
- **Official Solutions Catalog.** Eight ready-to-deploy operational Blueprints covering L1/L2 support, daily fiscal reconciliation, inbound SDR qualification, SRE on-call triage, friendly invoice recovery, HR onboarding, churn recovery, and brand guardianship.
- **Omnichannel Inbox & Pilot Mode.** Connect WhatsApp, Telegram, Zendesk, Intercom, or sandbox channels with webhook deduplication, live SSE thread streaming (Redis pub/sub), audio/image media rendering, an interactive channel simulator, bidirectional human handoff, and Pilot Mode (drafts/internal notes instead of direct customer replies).
- **Declarative tools + MCP.** Register `http` tools (SSRF/DNS-rebinding guard), `transform` tools (deterministic JMESPath with zero arbitrary code execution), or **Model Context Protocol (MCP)** servers. Sensitive channel and tool credentials are encrypted at rest with AES-256-GCM.
- **Multi-agent orchestration & Swarm Topology.** Combine isolated one-level **delegation** (`delegate_to_<alias>`) with event-driven **chaining** (`agent_completion` bounded by `MAX_CHAIN_DEPTH`), visualized in a layered React Flow + Dagre graph with summary panels and neighborhood focus.
- **Auditable runs, HITL feedback & closed-loop RAG.** Real-time SSE run timelines with durations, nested subagent traces, cached token counts, and exact `Decimal` cost accounting. Operators can rate runs, record corrected answers, and promote curated runs back into a knowledge base with `source_run_id` traceability.
- **Local-first RAG & persistent memory (LGPD-ready).** Knowledge bases run on PostgreSQL + `pgvector` with local FastEmbed ONNX embeddings (no extra API key; OpenAI embeddings optional). Supports both agent-level summary memory and per-contact dynamic memory with full LGPD purge.
- **Multi-tenant workspaces, pluggable Auth & RBAC.** Isolated workspaces with local JWT auth, Google/GitHub OAuth 2.0, optional Supabase/Firebase modes, and four workspace roles (`admin`, `builder`, `operator`, `viewer`) enforced across API routes and UI controls.
- **Monthly cost ceilings & auto-pause.** Logs warnings and flags amber rows at 80% spend; automatically pauses the agent at 100% until an operator explicitly resumes it.
- **Bilingual & theme-aware UI.** Complete `en-US` and `pt-BR` interface with server-rendered Light, Dark, and System themes (no flash on load).

## Interface Tour

### Solution Architect (Split-View Blueprint Designer)

Describe an operational workflow in plain language on the left and watch a declarative Blueprint YAML compile into a live React Flow topology on the right. Switch between **Graph** and **Raw YAML**, export the Blueprint, or apply it atomically into the active workspace.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/architect-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/architect-light.png" />
    <img alt="enxame v3 Solution Architect split-view showing conversational workflow design on the left and a live React Flow Blueprint topology preview on the right" src="docs/screenshots/architect-light.png" width="100%" />
  </picture>
</p>

### Swarm Topology

Visualizes every trigger, agent, delegation, and chain currently active in the workspace. Solid edges represent delegation inside a single run; dashed edges represent `agent_completion` chaining between separate runs (faded when disabled). Supports **Design with AI**, Blueprint import/export, node summary panels, and direct-neighborhood focus.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/topology-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/topology-light.png" />
    <img alt="enxame v3 topology screen with Blueprint import/export controls, layered Dagre layout, delegation and chaining edges, and summary panel open for support-triage" src="docs/screenshots/topology-light.png" width="100%" />
  </picture>
</p>

### Omnichannel Connectors & Sandbox Mode

Connect WhatsApp, Telegram, Zendesk, and Intercom channels with AES-256-GCM encrypted credentials, one-click webhook URL copying, and per-channel **Pilot Mode** vs. **Autonomous** delivery. Toggle **Sandbox** mode on any channel to bypass external egress while testing end-to-end flows inside the built-in **Channel Simulator**.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/channels-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/channels-light.png" />
    <img alt="enxame v3 channels page showing Zendesk, WhatsApp, Telegram, and Intercom connectors with Pilot Mode, Autonomous, and Sandbox toggles, webhook copy controls, and simulator shortcuts" src="docs/screenshots/channels-light.png" width="100%" />
  </picture>
</p>

### Omnichannel Conversations Inbox & Pilot Mode

Real-time inbox spanning Zendesk, WhatsApp, Telegram, and Intercom with live SSE status, channel filtering, audio/image attachments, and bidirectional human handoff. In Pilot Mode, agents post private internal notes linked straight back to the underlying run (`View agent run`) for fast operator approval or takeover.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/threads-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/threads-light.png" />
    <img alt="enxame v3 conversations inbox showing Zendesk, WhatsApp, and Telegram threads, a Pilot Mode internal agent note linked to run a3f91c20, and a human operator handoff reply" src="docs/screenshots/threads-light.png" width="100%" />
  </picture>
</p>

### Auditable Run Timeline, HITL Evaluation & Closed-Loop RAG

Every execution records a step-by-step history streamed live over SSE. Delegations fold subagent steps underneath the parent call with alias, step count, and subagent cost. Operators can submit positive/negative feedback with corrected answers and click **Promote to Knowledge Base** to feed validated resolutions back into RAG.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/run-timeline-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/run-timeline-light.png" />
    <img alt="enxame v3 run timeline showing HITL human feedback, Promote to Knowledge Base button, tool calls, expanded runbooks delegation with knowledge lookup score, and final reply" src="docs/screenshots/run-timeline-light.png" width="100%" />
  </picture>
</p>

### Official Solutions Catalog

Browse canonical multi-agent Blueprints filtered by department and deploy them in one click or customize them inside the Solution Architect before provisioning.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/templates-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/templates-light.png" />
    <img alt="enxame v3 official solutions catalog showing production-ready automation blueprint cards with category filters, setup times, required integrations, and ROI highlights" src="docs/screenshots/templates-light.png" width="100%" />
  </picture>
</p>

*Screenshots captured from the production-built v3 web interface running against sample operational data.*

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **API & Domain** | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2 (`asyncpg`), Alembic, `structlog`, `sse-starlette`, PyYAML |
| **Security & Auth** | `cryptography` (AES-256-GCM envelope encryption), PyJWT, `bcrypt`, Google/GitHub OAuth 2.0, optional Supabase/Firebase |
| **Agent Runtime** | LangGraph, LangChain Core, Anthropic & Google Gemini providers, JMESPath, Model Context Protocol (MCP) |
| **Queue & Scheduler** | Celery, Redis (broker + pub/sub for run & thread SSE), Celery Beat (`croniter`) |
| **Database & RAG** | PostgreSQL 16 + `pgvector`, FastEmbed (local ONNX, default), OpenAI embeddings (optional), `pypdf`, `python-docx` |
| **Web Interface** | Next.js 16 (App Router, standalone BFF proxy), React 19, TypeScript 5, Tailwind CSS 4, shadcn/ui, Radix UI, React Flow (`@xyflow/react`), Dagre |
| **Tracing (optional)** | Langfuse (Docker Compose profile) |
| **Testing & Tooling** | `pytest`, `respx`, `ruff`, `uv`, Vitest, ESLint |

## Getting Started

You need Docker with Compose, and one API key — Google or Anthropic, either is enough.

```bash
cp .env.example .env      # fill in GOOGLE_API_KEY or ANTHROPIC_API_KEY
make up                   # builds and starts everything, migrations included
make seed                 # registers one of everything so there is something to look at
```

Open <http://localhost:3000>. The interface is in English or Portuguese; the switch is in the sidebar footer, and it starts from your browser's own preference.

`make seed` registers a weather tool (a public Open-Meteo endpoint, no key needed), an agent that uses it, a knowledge base with one document, a coordinator/subagent pair, and a schedule that is **switched off**. Turn the schedule on only when you mean to: a cron running against a paid provider is a bill that grows while nobody is looking, which is a lesson this project learned twice.

To stop the stack: `make down`. To stop it and delete all data: `docker compose down -v`.

For deploying to a home server with Portainer (separate environment-based Compose file with memory caps and unpublished database ports), see [`docs/homelab.md`](docs/homelab.md).

## What the Pieces Are

| Concept | Role |
| --- | --- |
| **Workspace** | An isolated tenant boundary. Agents, tools, knowledge bases, channels, threads, contact memories, and runs belong strictly to one workspace. |
| **Tool** | One capability an agent may call: a declarative `http` request, a `transform` (JMESPath over existing run data), or an **MCP** server tool. |
| **Agent** | An objective, a model, and the tools/knowledge bases it may use. The objective becomes the system prompt. |
| **Subagent** | Another agent a coordinator may delegate a whole task to (`delegate_to_<alias>`), running in an isolated context. |
| **Trigger** | Starts a run automatically: a cron schedule, a webhook URL, a manual fire, or another agent finishing (`agent_completion`). |
| **Channel** | An external messaging integration (WhatsApp, Telegram, Zendesk, Intercom, or sandbox) handling ingress deduplication, egress replies, and Pilot Mode notes. |
| **Thread** | A persistent multi-turn conversation between an external contact and the workspace inside a channel — distinct from a Run, which is one agent execution triggered within it. |
| **Knowledge base** | Documents searched semantically via `pgvector`. The embedding model is locked at creation so similarity scores stay comparable. |
| **Run** | One execution, with a live timeline of every step, duration, cost, HITL evaluation, and optional promotion back into RAG. |
| **Blueprint** | A declarative YAML/JSON package defining tools, knowledge bases, agents, delegations, triggers, and channels for templates and import/export. |
| **Solution Architect** | The built-in AI assistant that turns natural-language requirements into live Blueprint drafts previewed as a graph and provisioned atomically. |
| **Topology** | The static wiring map of triggers, agents, delegations, and chains currently registered in the active workspace. |

## Operating It

- **The home page is the month.** Runs, tokens, and cost per agent, with outcome strips and each agent's ceiling beside its spend.
- **Monthly cost ceilings.** At 80% spend the run log records a warning (and the dashboard highlights the row in amber); at 100% the agent pauses itself and refuses every run until resumed. Resuming records a one-month override so the next run does not pause it again — the ceiling applies again from the following month.
- **Handing work to another agent (depth-1 delegation).** An agent can hold up to five subagents (`delegate_to_<alias>`). Each subagent runs in isolation (cannot see the coordinator's history), cannot delegate further, and failures return as text to the coordinator rather than crashing the run. Subagent costs are folded into the parent run priced at the subagent's own model rates.
- **Omnichannel Pilot Mode & human handoff.** Channels configured as `draft_internal_note` let agents draft answers as private internal notes linked to their run ID. Operators can monitor live threads, jump into the interactive channel simulator, take over a thread (`human`), reply directly, or return it to the agent.
- **Closed-loop RAG & contact memory (LGPD).** Curated runs can be promoted into a knowledge base with `source_run_id` provenance. Per-contact memories (`preference`, `context`, `constraint`) can be inspected, edited, or purged outright for LGPD compliance.
- **Safe lifecycle controls.** Tools can be switched off without deletion; agents with run history are archived rather than deleted; live runs can be cancelled while `pending` or `running`.

### When Something Is Stuck

| What you see | What it is | What to do |
| --- | --- | --- |
| A run stays `running` | Its worker died | The tick ends it within twenty minutes as `worker_lost`. Nothing to do. |
| A document stays `processing` | Same | The tick ends it within an hour; then press **Read again** on the document. |
| A run says `agent_paused` | The agent is not active | Open the agent: it says why, and offers to resume. |
| A run fails with a 404 from the vendor | Your key does not reach that model | On the agent form, press **Try this model**. It asks the vendor and tells you what it said. |
| The screen says it could not read the API | The API container is not running | `make logs` |

### Commands

```text
make up               build and start everything
make down             stop everything
make logs             follow the api and worker logs
make migrate          run migrations on their own
make seed             fill an empty instance with an example of each thing
make check            full gate: unit tests, lint, types, build (needs no server)
make check-all        the above plus integration tests (needs the stack up)
```

## Configuration

Everything lives in `.env`, and [`.env.example`](.env.example) documents each value and why it has the default it has. The key settings:

| Variable | Notes |
| --- | --- |
| `GOOGLE_API_KEY` / `ANTHROPIC_API_KEY` | At least one. The interface only offers providers you have a key for. |
| `DEFAULT_PROVIDER` / `DEFAULT_MODEL` | Default provider and model for new agents. |
| `ARCHITECT_PROVIDER` / `ARCHITECT_MODEL` | Optional LLM override for the Solution Architect (falls back to defaults above). |
| `ENCRYPTION_MASTER_KEY` | 32-byte hex key (`openssl rand -hex 32`) for AES-256-GCM encryption of channel and tool secrets. |
| `AUTH_DISABLED` / `AUTH_PROVIDER` | Authentication is off by default (`AUTH_DISABLED=true`) for local dev. Set `false` to enforce login + RBAC across `local`, `supabase`, or `firebase` modes (with optional Google/GitHub OAuth 2.0 keys). |
| `MAX_CHAIN_DEPTH` | Hard cap on `agent_completion` chain links. Stops infinite loops. |
| `TOOL_ALLOW_PRIVATE_IPS` | Off by default. Turning it on lets registered HTTP tools reach your own network. |
| `CORS_ORIGINS` | Allowed browser origins when calling the API directly. Keep this narrow. |
| `DEFAULT_EMBEDDING_PROVIDER` / `OPENAI_API_KEY` | Local `fastembed` is the default and needs no key. Set `OPENAI_API_KEY` only if a base uses OpenAI embeddings. |

### Tracing (optional)

Langfuse answers a question the timeline cannot: how runs *compare* over time. It is off by default.

```bash
docker compose --profile tracing up -d      # starts Langfuse on http://localhost:3001
```

Create a project there, paste its keys into `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, set `LANGFUSE_HOST=http://langfuse:3000`, and restart the worker. All three or none: without the host, the client would send traces to Langfuse's cloud, which is why it has no default.

## What This Is Not, Yet

Stated plainly, because each of these is a deliberate scope boundary:

- **Auth defaults to off for local dev.** Set `AUTH_DISABLED=false`, configure `JWT_SECRET` (and optional OAuth/Supabase credentials), and set `ENCRYPTION_MASTER_KEY` before exposing an instance beyond localhost.
- **Webhook URLs are bearer credentials.** A webhook trigger's URL carries its token; it is shown once, kept out of logs, and can be regenerated (intentionally breaking senders on the old URL).
- **No mid-run human approval pause primitive.** Human-in-the-loop today works through **Pilot Mode** (private internal notes/drafts) and thread handoff to an operator, rather than halting a LangGraph tool call mid-execution waiting for an async resume.
- **Editing an agent does not version it.** Historical runs are read alongside the configuration the agent holds now.
- **Delegation stops at depth 1.** Subagents cannot delegate further — enforced when saving and again at runtime to keep context expansion and cost predictable.

## Development

```text
apps/api/     FastAPI backend, LangGraph runtime, MCP & channel adapters, Blueprints, Solution Architect, Celery worker/beat, Alembic
apps/web/     Next.js 16 interface, multi-tenant BFF proxy, SSE clients, Topology graph, Solution Architect split-view
docs/         design specs, phase plans, ADRs, homelab guide, screenshots
```

Source code, comments, and commit messages are in English; design specs, phase plans, and ADRs under `docs/` are in Portuguese, which is the author's working language.

`make check` is the offline gate (unit tests, Ruff, TypeScript, ESLint, Next build). `make check-all` adds the Postgres/Redis integration tests, which require `make up` first.

## License

Released under the [MIT License](LICENSE).
