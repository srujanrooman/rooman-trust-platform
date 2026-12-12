# Backend image (api, worker, migrate). Python 3.12 until POC-1 validates 3.14 (ADR-023).
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY backend/pyproject.toml backend/pyproject.toml
COPY backend/src backend/src
RUN pip install ./backend

COPY backend/alembic.ini backend/alembic.ini
COPY backend/migrations backend/migrations

RUN useradd --system --uid 10001 --no-create-home trust
USER 10001
WORKDIR /app/backend
EXPOSE 8000
