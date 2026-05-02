# syntax=docker/dockerfile:1

# ── base ──────────────────────────────────────────────────────────────────────
FROM python:3.12-slim AS base

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home app
WORKDIR /app
ENV PYTHONPATH=/app

# ── production ────────────────────────────────────────────────────────────────
FROM base AS production

COPY api/requirements.txt ./requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

COPY shared/ ./shared/
COPY api/src/ ./src/

USER app
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ── development ───────────────────────────────────────────────────────────────
FROM production AS development

USER root
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install pytest ruff ipython

USER app
