# Running enxame on a home server

For a Portainer stack on a machine you own. `docker-compose.homelab.yml` is the file; this is
what to put in the panel and what to know afterwards.

If you are running this on your laptop to develop it, you want the README and
`docker-compose.yml` instead. The two files are separate targets and neither is an override of
the other — `docker-compose.yml` publishes Postgres and Redis on the loopback because the
integration suite reaches them there, and this one publishes neither.

## Before you start

**There is no login.** The README says it plainly and it is the first thing to decide about,
because a home server changes what it means: on a laptop the interface is reachable by whoever
is sitting at it, and on a server it is reachable by every device on the network — including
the ones you did not choose, like a guest phone or anything that has quietly joined the wifi.
`CORS_ORIGINS` does not help here; it stops a *page* from driving the API, not a person. If
that is not acceptable, put the stack behind something that authenticates before you expose it,
and treat this document as the layer underneath that.

**The build runs on the server.** Portainer clones the repository and builds both images there.
Budget a few minutes and roughly 3 GB of disk: the api image carries the local embedding model,
which is about 200 MB downloaded at build time, and `next build` wants around 2 GB of memory
while it runs.

## Deploying

Portainer → **Stacks** → **Add stack** → **Repository**.

| Field | Value |
| --- | --- |
| Repository URL | wherever this repository lives |
| Compose path | `docker-compose.homelab.yml` |

Then fill the **Environment variables** panel from the table below and deploy. Migrations run
on their own: the `migrate` service runs `alembic upgrade head` and the api waits for it to
finish before it starts.

### The variables

Two have no default and the deploy stops without them. That is deliberate in both cases — a
default password on a shared machine and a CORS list that describes nobody are each worse than
a deploy that refuses and says which line is missing.

| Variable | Required | What it is |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | **yes** | Anything long and random. The database is not published outside the stack network, but this is a machine that runs other people's containers. |
| `PUBLIC_ORIGIN` | **yes** | `http://<server-ip>:<WEB_PORT>` — where you open the interface from a browser. |
| `GOOGLE_API_KEY` | one of the two | From AI Studio. |
| `ANTHROPIC_API_KEY` | one of the two | From the Anthropic console. |
| `WEB_PORT` | no (3000) | Change it if 3000 is taken. |
| `API_PORT` | no (8000) | Change it if 8000 is taken. |
| `WORKER_CONCURRENCY` | no (2) | Drop to 1 if the machine is tight — see the memory note below. |
| `LANGFUSE_PUBLIC_KEY` | no | All three or none. |
| `LANGFUSE_SECRET_KEY` | no | |
| `LANGFUSE_HOST` | no | `https://us.cloud.langfuse.com` or `https://cloud.langfuse.com`, matching the region the keys were issued in. Keys from one region do not authenticate against the other. |
| `OPENAI_API_KEY` | no | Embeddings only, and only if a knowledge base is registered against OpenAI. |
| `DEFAULT_PROVIDER` | no (google) | |
| `DEFAULT_MODEL` | no (gemini-3.5-flash) | |
| `MAX_ITERATIONS` | no (15) | |
| `MAX_CHAIN_DEPTH` | no (5) | |
| `RUN_SOFT_TIME_LIMIT` | no (600) | |
| `TOOL_ALLOW_PRIVATE_IPS` | no (false) | See below. It means something different here than it does on a laptop. |
| `LOG_LEVEL` | no (INFO) | |

Everything else keeps the default the code ships, which `.env.example` documents and explains.

### If a port is taken

`WEB_PORT` and `API_PORT` exist because a home server has usually claimed 3000 and 8000 for
something else already. To see what is taken:

```bash
docker ps --format '{{.Names}}\t{{.Ports}}' | sort
```

Change the variable in the panel and redeploy. Remember `PUBLIC_ORIGIN` carries `WEB_PORT` in
it — they move together, and a mismatch shows up as the interface working while a direct call
to the API port is refused.

`API_PORT` is only needed if something outside the stack posts to a webhook trigger. The
interface does not use it: the browser talks to the Next process, which forwards to `api:8000`
across the stack's own network. If you run agents only from the interface and from schedules,
you can delete the `ports` line on the api service.

## First run

Migrations are automatic. The example data is not:

Portainer → **Containers** → the `api` container → **Console** → `/bin/sh`, then:

```sh
python -m enxame.seed
```

It registers one of everything — a weather tool on a public endpoint, an agent that uses it, a
knowledge base with a document, a pair of agents where one delegates to the other, and a
schedule that is **switched off**. Leave the schedule off until you mean it. A cron firing
against a paid provider on a machine that is always on is a bill nobody is watching, which is
the reason the seed ships it disabled.

## Memory

Rough ceilings, set per service so this stack cannot starve whatever else the machine runs:

| | |
| --- | --- |
| worker | 2 GB |
| api | 1 GB |
| postgres | 1 GB |
| web | 512 MB |
| migrate | 512 MB |
| beat, redis | 256 MB each |

About 5 GB of ceiling, and well under that at rest. The worker is the one to raise first if a
container is being killed, and `WORKER_CONCURRENCY=1` is the cheaper lever: each slot can hold
a full agent run and the local embedding model at once, so halving the slots is most of the
saving.

Langfuse is not in this file. Self-hosting it is six containers whose published sizing is 25.5
GiB — 8 GiB for ClickHouse alone — which is why this deployment points at Langfuse Cloud
instead. The free tier is 50k units a month, counting traces, observations and scores; an agent
at 15 iterations spends dozens per run, so the ceiling arrives somewhere around a thousand runs.

## Things worth knowing

**`TOOL_ALLOW_PRIVATE_IPS` reads differently here.** On a laptop it is a development
convenience. On a home server, turning it on lets any registered tool reach the router, the
NAS, and every other container on the box — including this stack's own Postgres. Leave it off
unless a specific tool needs a specific internal address, and remember that the description an
agent reads is what decides whether it calls that tool.

**Tool secrets need a line in the compose file.** `TOOL_SECRET_*` variables are named when you
register a tool, and the api reads them straight from the process environment. The stack passes
an explicit list of variables — that is what makes it deployable from a Git repository at all,
since `.env` is gitignored and never arrives in the clone — so a new secret means adding it to
`x-enxame-env` in `docker-compose.homelab.yml` as well as to the panel.

**Back up two volumes.** `pgdata` holds everything the interface shows; `kb_files` holds the
uploaded documents, and a knowledge base without them cannot be re-read. A dump is friendlier
than copying the volume:

```sh
docker exec <postgres-container> pg_dump -U enxame enxame > enxame-$(date +%F).sql
```

**Redeploying rebuilds.** Portainer's re-pull and redeploy fetches the repository and builds
again on the server. The data survives — the volumes are not touched — but the build takes the
same few minutes it did the first time.

**Updating Portainer or Docker restarts your containers.** They come back on their own:
everything except the one-shot `migrate` is `restart: unless-stopped`. A run that was executing
at the time is picked up as orphaned and closed as `worker_lost` within twenty minutes, which
is the tick doing its job rather than something to fix.
