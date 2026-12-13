#!/bin/sh
# Container entrypoint: migrate, optionally seed a demo, then serve.
#
# Why this exists: a deployment platform starts *this* container and nothing else, so the migration chain
# has to run before the first request or the API boots against a schema that does not exist yet. The laptop
# stack (`docker compose`) runs migrations in its own `migrate` service, and `alembic upgrade head` is
# idempotent — running it here as well is a no-op there, and it is the difference between a working deploy
# and a crash loop.
#
# The demo seed is opt-in and never runs by itself: `SEED_DEMO=1` plus `SEED_PASSWORD` (and the seed itself
# refuses a database that already has users). A production container leaves both unset and this step is
# skipped entirely.
set -eu

echo "[entrypoint] alembic upgrade head"
alembic upgrade head

if [ "${SEED_DEMO:-0}" = "1" ]; then
  echo "[entrypoint] seeding the demo dataset (SEED_DEMO=1)"
  # a second boot must not fail the service: the seed refuses a database that already has users, and that
  # refusal is the desired outcome, not an error
  python scripts/seed_demo.py || echo "[entrypoint] demo seed skipped (database already seeded)"
fi

echo "[entrypoint] starting uvicorn on port ${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
