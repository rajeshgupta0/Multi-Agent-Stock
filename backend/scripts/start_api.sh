#!/bin/sh
# Start the production API. Migrations run once, before the server starts (never per request).
# Set MIGRATE_ON_START=false where a separate release step runs them.
set -e
if [ "${MIGRATE_ON_START:-true}" = "true" ]; then
  alembic upgrade head
fi
# Without REDIS_URL, research runs and rate limits live in the process: keep one worker.
exec gunicorn app.main:app \
  --worker-class uvicorn_worker.UvicornWorker \
  --workers "${WEB_CONCURRENCY:-1}" \
  --bind "0.0.0.0:${PORT:-8000}" \
  --timeout 180 --graceful-timeout 30 \
  --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --access-logfile /dev/null
