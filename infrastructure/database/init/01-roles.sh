#!/bin/sh
# Runs once on first PostgreSQL start. POSTGRES_USER (trust_owner) owns the schema and runs
# migrations. trust_app is the NON-owner runtime role: no SUPERUSER, no BYPASSRLS, no CREATEDB.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE ROLE trust_app LOGIN PASSWORD '${TRUST_APP_PASSWORD}'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO trust_app;
GRANT USAGE ON SCHEMA public TO trust_app;
CREATE EXTENSION IF NOT EXISTS vector;
SQL
