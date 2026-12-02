# Local Development

## Prerequisites
Python 3.12+ (3.14 is the target pending POC-1), Node 24, Docker Desktop with Compose v2, Git. Optional: `pre-commit`, `k6`, `make` (on Windows use the commands in the Makefile directly).

## 1. Configure
```bash
cp .env.example .env     # local-only placeholder credentials; never commit .env
```
Use `127.0.0.1`, not `localhost`, in URLs: on Windows with Docker Desktop `localhost` can resolve to IPv6 and hang.

## 2. Install
```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e "backend[dev]"      # Linux/macOS: .venv/bin/python
cd apps/web && npm ci
```

## 3. Infrastructure
```bash
docker compose up -d postgres rabbitmq minio minio-init
docker compose ps
```
First start of PostgreSQL runs `infrastructure/database/init/01-roles.sh`: creates the non-owner runtime role `trust_app` (no SUPERUSER, no BYPASSRLS) and the `vector` extension. If you change role passwords later, recreate the volume: `docker compose down -v`.

## 4. Database and migrations
```bash
cd backend && ../.venv/Scripts/python -m alembic upgrade head
```
Migrations run as the **owner** role (`TRUST_MIGRATION_DATABASE_URL`); the app runs as `trust_app` (`TRUST_DATABASE_URL`).
New migration: `alembic revision -m "short_slug"` → file `YYYYMMDD_<rev>_<slug>.py`. Hand-write RLS policy + grants in the same migration as the table. Never edit an applied migration.

## 5. Run
```bash
cd backend && ../.venv/Scripts/python -m uvicorn trust.api.app:create_app --factory --reload   # http://127.0.0.1:8000/docs
cd backend && ../.venv/Scripts/python -m trust.workers                                           # worker
cd apps/web && npm run dev                                                                       # http://127.0.0.1:5173
```
Everything in containers: `docker compose up -d --build`; stop: `docker compose down` (add `-v` to delete data).

## 6. Test
```bash
.venv/Scripts/python -m pytest tests/unit tests/security              # no Docker needed
.venv/Scripts/python -m pytest tests/integration                      # Testcontainers (needs Docker daemon)
TRUST_TEST_USE_COMPOSE=1 TRUST_TEST_SERVICES=1 pytest tests/integration   # against the compose stack (+ RabbitMQ, MinIO checks)
cd apps/web && npm test
cd apps/web && npx playwright install chromium && npm run e2e         # stack must be up
```
Fixtures: `tests/conftest.py` (isolated PostgreSQL, owner + app engines). Test DB isolation = ephemeral container (or unique tenant ids when using compose). Mock external services at the port boundary (`ObjectStore`, broker), never the database for RLS tests.

## 7. Quality
`make lint typecheck secrets` — ruff, mypy strict, ESLint, tsc, Prettier, tracked-file secret check. `pre-commit install --hook-type pre-commit --hook-type commit-msg`.

## 8. Backup and restore (development)
`make backup` writes a `pg_dump -Fc` file to `backups/` (gitignored); `make restore FILE=backups/<file>.dump` restores it. Local data only — never use production data in development.

## 9. Docker commands
`docker compose ps | logs -f <svc> | exec postgres psql -U trust_owner -d trust | down | down -v`. RabbitMQ UI `http://127.0.0.1:15672`, MinIO console `http://127.0.0.1:9001`.
