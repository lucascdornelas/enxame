FROM python:3.12-slim

# curl is here for the api service's healthcheck in docker-compose.yml, which is what makes
# `depends_on: service_healthy` mean "answering requests" rather than "process started".
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Pinned rather than :latest. A build of this image is supposed to be a function of the
# repository, and a floating tag makes it a function of the day it ran — the one thing that
# turns "works here, fails in CI" into a question nobody can answer from the diff.
COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /usr/local/bin/uv

WORKDIR /app

# Dependencies before source, so that editing a module does not reinstall the world.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY alembic ./alembic
COPY src ./src

ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src

# Unprivileged, and after the installs so that the virtualenv is not writable by the user
# running the code. A tool executor that fetches arbitrary URLs is the whole product here,
# so the process that does it should not also be root inside its container.
RUN useradd --create-home --uid 10001 enxame && chown -R enxame:enxame /app
USER enxame

# `--factory`, because there is no module-level `app`: building the application at import
# time made the module un-importable without a full environment, which broke test collection
# and would make a misconfiguration surface as an import error rather than a startup one.
CMD ["uvicorn", "--factory", "enxame.api.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
