"""ASGI entrypoint: `uvicorn apps.api.main:app` (or `trust.api.app:create_app --factory`)."""

from trust.api.app import create_app

app = create_app()
