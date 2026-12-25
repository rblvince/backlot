# Build from the lab root so every gear is in the context (Dockerfile.dockerignore keeps it to the gears):
#   docker build -f backlot/Dockerfile -t backlot:0.2.0 .
# Voices (Take Two) need the local Kokoro models and stay outside the image: `backlot run N --voices` on the host.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
COPY --from=node:26-slim /usr/local/bin/node /usr/local/bin/node
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && apt-get clean && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 1000 backlot && mkdir /runs && chown backlot /runs
WORKDIR /lab
COPY --chown=backlot chekhov/package.json chekhov/
COPY --chown=backlot chekhov/src chekhov/src
COPY --chown=backlot shot-caller/pyproject.toml shot-caller/uv.lock shot-caller/.python-version shot-caller/
COPY --chown=backlot shot-caller/src shot-caller/src
COPY --chown=backlot red-pen/pyproject.toml red-pen/uv.lock red-pen/.python-version red-pen/README.md red-pen/
COPY --chown=backlot red-pen/src red-pen/src
COPY --chown=backlot backlot/pyproject.toml backlot/uv.lock backlot/.python-version backlot/
COPY --chown=backlot backlot/src backlot/src
USER backlot
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.12
RUN cd shot-caller && uv sync --frozen --no-dev && cd ../red-pen && uv sync --frozen --no-dev && cd ../backlot && uv sync --frozen --no-dev
# The series (puntata/) is mounted read-only at run time; reports go to /runs.
WORKDIR /lab/backlot
ENTRYPOINT ["uv", "run", "--frozen", "--no-dev", "backlot", "run", "--lab", "/lab", "--runs", "/runs"]
