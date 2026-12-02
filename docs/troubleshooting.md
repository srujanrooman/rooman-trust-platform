# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| DB/MinIO/RabbitMQ commands hang on Windows | `localhost` resolves to IPv6 and stalls through Docker Desktop | Use `127.0.0.1` in all URLs (as `.env.example` does) |
| `failed to connect to the docker API` | Docker Desktop not running | Start Docker Desktop, wait for the engine, retry |
| `password authentication failed for user "trust_app"` | Volume was created with an older password | `docker compose down -v` then `up` (re-runs init script; deletes local data) |
| `permission denied for table …` as `trust_app` | Migration did not grant privileges | Add the GRANT to the migration (never grant to PUBLIC) |
| Query returns zero rows unexpectedly | No tenant context set (RLS default-deny) | Use `tenant_session(tenant_id)`; this is the intended safe failure |
| `pull access denied for minio/minio` | MinIO stopped publishing on Docker Hub | Compose uses `cgr.dev/chainguard/minio`; override with `MINIO_IMAGE` |
| Integration tests skipped | No Docker daemon for Testcontainers | Start Docker, or use compose mode (`TRUST_TEST_USE_COMPOSE=1`) |
| `/health/ready` returns 503 | Database unreachable | Check `docker compose ps`, credentials in `.env` |
| Web shows "API unreachable" | API not running or CORS origin mismatch | Start API; set `TRUST_CORS_ORIGINS` to the web origin |
| `npm ci` fails with lockfile mismatch | Edited package.json without installing | Run `npm install` and commit the lockfile |
| Worker `--check` fails | RabbitMQ not healthy yet | Wait for `rabbitmq (healthy)`; check credentials |
| `pip install` fails with `No such file or directory` on a `botocore` data file (Windows) | Path exceeds 260 characters | Clone to a short path (e.g. `C:/dev/rooman-trust-platform`) or enable Windows long paths |
