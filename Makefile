.PHONY: setup up down logs migrate test test-unit test-integration lint typecheck format secrets web-test backup restore

PY := .venv/Scripts/python
ifeq ($(OS),Windows_NT)
else
PY := .venv/bin/python
endif

setup:
	python -m venv .venv
	$(PY) -m pip install -e "backend[dev]"
	cd apps/web && npm ci
	cp -n .env.example .env || true

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

migrate:
	cd backend && ../$(PY) -m alembic upgrade head

lint:
	cd backend && ../$(PY) -m ruff check . ../tests ../apps ../scripts && ../$(PY) -m ruff format --check . ../tests ../apps ../scripts
	cd apps/web && npm run lint

typecheck:
	cd backend && ../$(PY) -m mypy src
	cd backend && ../$(dir $(PY))lint-imports
	cd apps/web && npm run typecheck

format:
	cd backend && ../$(PY) -m ruff check --fix . ../tests ../apps ../scripts && ../$(PY) -m ruff format . ../tests ../apps ../scripts
	cd apps/web && npm run format

test-unit:
	$(PY) -m pytest tests/unit tests/security --cov=trust --cov-report=term-missing

test-integration:
	$(PY) -m pytest tests/integration -m integration

test: test-unit test-integration
	cd apps/web && npm test

secrets:
	$(PY) scripts/check_no_secrets.py

backup:
	docker compose exec -T postgres sh -c 'pg_dump -U "$$POSTGRES_USER" -Fc "$$POSTGRES_DB"' > backups/trust-$$(date +%Y%m%d-%H%M%S).dump

restore:
	@test -n "$(FILE)" || (echo "usage: make restore FILE=backups/x.dump" && exit 1)
	docker compose exec -T postgres sh -c 'pg_restore -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --clean --if-exists' < $(FILE)
