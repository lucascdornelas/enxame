# enxame

Self-hosted platform for operational automation with AI agents. You register tools, agents,
triggers and knowledge bases through a web interface; the agents run on their own when the
triggers fire.

Everything runs on your machine. The only thing that leaves it is the call to whichever model
provider you configure.

---

## Getting started

You need Docker with Compose, and one API key — Google or Anthropic, either is enough.

```bash
cp .env.example .env      # then fill in GOOGLE_API_KEY or ANTHROPIC_API_KEY
make up                   # builds and starts everything, migrations included
make seed                 # one of everything, so there is something to look at
```

Open <http://localhost:3000>. The interface is in English or Portuguese; the switch is in the
header, and it starts from your browser's own preference.

`make seed` registers a weather tool (a public endpoint, no key needed), an agent that uses
it, a knowledge base with one document, a pair of agents where one hands work to the other,
and a schedule that is **switched off**. Turn the schedule on only when you mean to: a cron
running against a paid provider is a bill that grows while nobody is looking, which is a
lesson this project learned twice.

To take it down: `make down`. To take it down and destroy the data: `docker compose down -v`.

## What the pieces are

| | |
| --- | --- |
| **Tool** | One call an agent may make — an HTTP request, or a `transform` that reshapes data already in the run. The *description* is what the model reads to decide whether to call it, so it is worth writing carefully. |
| **Agent** | An objective, a model, and the tools it may call. The objective becomes the system prompt. |
| **Subagent** | Another agent this one may hand a whole task to. It appears to the model as one more tool, and it runs on its own. |
| **Trigger** | What starts a run without anybody clicking: a schedule, a webhook URL, or another agent finishing. |
| **Knowledge base** | Documents an agent may search. The embedding model is fixed when the base is created, because every vector in it is computed by that model. |
| **Run** | One execution, with a timeline of every step: what the model said, what it called, what came back, and what it cost. |

## Operating it

**The home page is the month.** Runs, tokens and cost per agent, with each agent's ceiling
beside its spend.

**Give an agent a monthly ceiling.** At 80% the run log records a warning; at 100% the agent
pauses itself and refuses every run until somebody resumes it. Resuming records that you
decided to continue, so the next run does not pause it again — the ceiling applies from the
following month.

**Tools can be switched off** without being deleted, which is the lever to reach for when one
is misbehaving and agents still hold it.

**Agents are archived, not deleted**, once they have run. Deleting one would take its runs,
steps and cost with it, and that is usually the record you want.

**A run can be cancelled** while it is pending or running.

### Handing work to another agent

An agent can hold up to five **subagents**. Each one gets an *alias* and a *task hint* on the
agent's form, and together they become a tool the model can call: `delegate_to_<alias>`, with
the hint as its description. Write the hint the way you would write a tool's description — it
is the only text the model reads when deciding whether to hand the work over.

Three things are worth knowing before you build one:

- **The subagent cannot see the conversation.** It gets the task and nothing else, and it
  answers once. That isolation is the point: without it a delegation would cost the whole
  history twice over. It also means the coordinator has to spell the task out.
- **Delegation is one level deep.** An agent that is somebody's subagent cannot have subagents
  of its own, and the form will not offer it any. Two levels is a cost nobody can predict.
- **A subagent that fails does not fail the run.** The error comes back to the coordinator as
  text, and the coordinator decides what to do about it. The same is true of a subagent that
  hits its own iteration limit: what it managed comes back, marked as partial.

In the run's timeline a delegation is its own step, with the subagent's steps folded into a
block underneath it — collapsed, headed by the alias, how many steps it took and what they
cost. The cost is added to the coordinator's run, priced at the subagent's own model.

An agent that somebody delegates to cannot be deleted while the link exists; remove it from
the coordinator first.

### When something is stuck

| What you see | What it is | What to do |
| --- | --- | --- |
| A run stays `running` | Its worker died | The tick ends it within twenty minutes as `worker_lost`. Nothing to do. |
| A document stays `processing` | Same | The tick ends it within an hour; then press **Read again** on the document. |
| A run says `agent_paused` | The agent is not active | Open the agent: it says why, and offers to resume. |
| A run fails with a 404 from the vendor | Your key does not reach that model | On the agent form, press **Try this model**. It asks the vendor and tells you what it said. |
| The screen says it could not read the API | The API container is not running | `make logs` |

### Commands

```
make up               build and start everything
make down             stop everything
make logs             follow the api and worker logs
make migrate          run migrations on their own
make seed             fill an empty instance with an example of each thing
make check            the full gate: tests, lint, types, build (needs no server)
make check-all        the above plus the integration tests (needs the stack up)
```

## Configuration

Everything lives in `.env`, and `.env.example` documents each value and why it has the default
it has. The ones worth knowing about:

| | |
| --- | --- |
| `GOOGLE_API_KEY` / `ANTHROPIC_API_KEY` | At least one. The interface only offers providers you have a key for. |
| `DEFAULT_PROVIDER` / `DEFAULT_MODEL` | What a new agent starts on. |
| `MAX_CHAIN_DEPTH` | How many links a chain of agents may have. It is a real barrier: a loop stops here. |
| `TOOL_ALLOW_PRIVATE_IPS` | Off. Turning it on lets a registered tool reach your own network. |
| `CORS_ORIGINS` | Which pages may talk to the API. There is no login yet, so this is the only thing between the API and a hostile page — see below. |

### Tracing (optional)

Langfuse answers a question the timeline cannot: how runs *compare* over time. It is off by
default.

```bash
docker compose --profile tracing up -d      # starts langfuse on http://localhost:3001
```

Create a project there, paste its keys into `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`,
set `LANGFUSE_HOST=http://langfuse:3000`, and restart the worker. All three or none: without
the host, the client would send your traces to Langfuse's cloud, which is why it has no
default.

## What this is not, yet

Stated plainly, because each of these is a decision rather than an oversight:

- **There is no login.** Anyone who can reach the port can drive the instance. It is built to
  run on your own machine; `CORS_ORIGINS` is what keeps a page you visit from driving it, and
  it is not a substitute for authentication.
- **Webhook URLs are the credential.** A webhook trigger's URL contains its token. It is shown
  once, kept out of the logs, and can be regenerated — which breaks every sender using the old
  one, on purpose.
- **Tool credentials come from the environment**, as `TOOL_SECRET_*` variables, so adding one
  means restarting the container.
- **Editing an agent does not version it.** A run from last week is read under the
  configuration the agent has now.
- **Delegation goes one level and no further.** A subagent cannot delegate. The limit is what
  keeps the expansion of context and cost predictable, and it is enforced when you save the
  agent and again when the run starts.

## Development

The code is Python (FastAPI, LangGraph, Celery) and TypeScript (Next.js).

```
apps/api/     the API, the worker, the domain
apps/web/     the interface
docs/         the design spec and the plan for each phase
```

Source, comments and commit messages are in English; the specs and plans under
`docs/superpowers/` are in Portuguese, which is the author's working language.

`make check` is the gate and runs without a server. `make check-all` adds the integration
tests, which need `make up` first.
