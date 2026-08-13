# Shortcuts for the compose stack. `make up` needs a `.env`: copy `.env.example` and fill in
# at least one of ANTHROPIC_API_KEY and GOOGLE_API_KEY.
.PHONY: up down logs migrate test test-integration test-all lint

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api worker

migrate:
	docker compose run --rm migrate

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
