# Shortcuts for the compose stack. `make up` needs a `.env`: copy `.env.example` and fill in
# at least one of ANTHROPIC_API_KEY and GOOGLE_API_KEY.
.PHONY: up down logs migrate seed test test-integration test-all lint web check check-all

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api worker

migrate:
	docker compose run --rm migrate

# One of everything the product is made of, so a fresh instance demonstrates something
# without an operator having to invent a plausible tool first. Idempotent, so running it
# twice is safe — and the trigger it creates is **disabled**, because a seed that starts
# firing on somebody else's machine spends their provider quota. See `enxame/seed.py`.
seed:
	docker compose run --rm api python -m enxame.seed

# The default suite. Integration tests are deselected by `addopts` in pyproject.toml,
# so this needs no server and is what runs on every change.
test:
	cd apps/api && uv run pytest -q

# The other half, and the reason this target spells out `-m integration`: passing
# nothing would inherit the `not integration` from `addopts` and run exactly what
# `make test` does, while reporting itself as the full suite. The URLs point at
# localhost because these run on the host, against the ports the compose file
# publishes there — `.env` names the service hostnames, which resolve only inside
# the compose network.
#
# GOOGLE_API_KEY is set for the same reason ANTHROPIC_API_KEY is, and it is now the
# load-bearing one: these tests create agents without naming a provider, so they take
# the default, and `AgentCreate` refuses a provider this deployment has no key for.
# Neither value is ever sent anywhere — no test in this suite calls a provider.
test-integration:
	cd apps/api && env ANTHROPIC_API_KEY=x GOOGLE_API_KEY=x DATABASE_URL=postgresql+asyncpg://enxame:enxame@localhost:5432/enxame REDIS_URL=redis://localhost:6379/0 uv run pytest -m integration -v

test-all: test test-integration

lint:
	cd apps/api && uv run ruff check . && uv run ruff format --check .

# The web half of the gate, in the order that fails cheapest first: the unit tests before
# the type check, and `next build` last because it is the slowest by a wide margin and
# almost never the first thing to break.
web:
	cd apps/web && npm test && npx tsc --noEmit && npm run lint && npm run build

# One command for everything that runs without a server, which is the point of it existing.
# Six commands across two directories was the previous answer, and a checkpoint that costs
# six commands is a checkpoint that gets skipped — the gate has to be cheaper than the
# temptation to trust the last one.
#
# `test-integration` is deliberately *not* here, for the same reason `addopts` deselects
# those tests by default: this has to stay runnable on a machine with no Postgres. A gate
# that goes red for want of infrastructure is a gate whose red nobody reads.
check: test lint web

# The full gate, for the block boundaries and before anything is called finished. Needs the
# compose stack up: `make up` first.
check-all: check test-integration
