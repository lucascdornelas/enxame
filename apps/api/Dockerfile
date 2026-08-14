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

ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src

# The local embedding model, downloaded at build time into the image.
#
# Technically CA1 holds either way — fastembed fetches the weights itself on first use, so
# `docker compose up` still needs no manual step. In practice that is a first ingestion that
# stalls for a minute or two with nothing on screen explaining why, and an ingestion that
# fails outright on a machine with no route to the internet. Two hundred megabytes in the
# image buys a first run that is fast and offline.
#
# Placed before the source copy so that editing a module does not re-download it, and the
# variable is set for the run as well: the same path is where the loader looks.
ENV FASTEMBED_CACHE_PATH=/app/.fastembed
RUN python -c "\
from fastembed import TextEmbedding; \
TextEmbedding(model_name='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"

COPY alembic.ini ./
COPY alembic ./alembic
COPY src ./src

# Unprivileged, and after the installs so that the virtualenv is not writable by the user
# running the code. A tool executor that fetches arbitrary URLs is the whole product here,
# so the process that does it should not also be root inside its container.
RUN useradd --create-home --uid 10001 enxame && chown -R enxame:enxame /app

# The upload directory, created *in the image* and owned by that user — which is the only
# moment its ownership can be set. Docker seeds a fresh named volume from the image's
# directory, permissions included; with nothing at this path in the image it creates one
# owned by root, and the unprivileged process cannot write a single document.
#
# Found by the phase 3 verification and by nothing before it: every test wrote to a directory
# the test user already owned, so the failure needed the real image, the real volume and the
# real user at once. It surfaced as ``PermissionError`` from inside a thread pool on an upload
# that had already been validated and accepted.
#
# `KNOWLEDGE_STORAGE_ROOT` must agree with this path — and the volume must be mounted into
# both the api and the worker, since one writes the file and the other reads it.
ENV KNOWLEDGE_STORAGE_ROOT=/data/files
RUN mkdir -p /data/files && chown -R enxame:enxame /data

USER enxame

# `--factory`, because there is no module-level `app`: building the application at import
# time made the module un-importable without a full environment, which broke test collection
# and would make a misconfiguration surface as an import error rather than a startup one.
CMD ["uvicorn", "--factory", "enxame.api.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
