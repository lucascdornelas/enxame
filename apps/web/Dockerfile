# Three stages, and the last one is the image: a single-stage build ships the compiler, the
# test runner and every source file that produced the bundle, in a container that only has to
# answer HTTP.
#
# `node:22-slim` rather than a floating tag, at the same granularity as `python:3.12-slim` in
# apps/api: a build of this image should be a function of the repository, not of the day it
# ran.
FROM node:22-slim AS deps

WORKDIR /app

# Dependencies before source, so that editing a component does not reinstall the world.
# `npm ci` rather than `npm install`: it installs the lockfile exactly and fails if
# package.json has drifted from it, which is the difference between a reproducible image and
# one that resolved a new minor version this morning.
COPY package.json package-lock.json ./
RUN npm ci


FROM node:22-slim AS build

WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# No telemetry from a self-hosted build. Nothing here is Vercel's to know.
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build


FROM node:22-slim AS runtime

WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    # The standalone server binds 0.0.0.0 by default, but stated here rather than inherited:
    # a bind to localhost inside a container is unreachable from the compose network, and it
    # is the sort of default nobody thinks to check.
    HOSTNAME=0.0.0.0

# The `node` user ships with the image at uid 1000, so unlike apps/api there is nothing to
# create. Same reason as there: the process that serves this should not be root. Ownership
# goes with the copies because the standalone server writes its cache under `.next`.
COPY --from=build --chown=node:node /app/public ./public
COPY --from=build --chown=node:node /app/.next/standalone ./
# Not copied by the standalone trace — it assumes a CDN serves them. There is no CDN here.
COPY --from=build --chown=node:node /app/.next/static ./.next/static

USER node

EXPOSE 3000

CMD ["node", "server.js"]
