#!/bin/sh
# Wait for the database volume, migrate, then start the requested process.
set -eu

cd /app

if [ ! -w /app/data ]; then
  echo "data volume is not writable by uid $(id -u)" >&2
  exit 1
fi

alembic -c engine/alembic.ini upgrade head

case "${1:-api}" in
  api)
    exec uvicorn clauseai.api.main:app \
      --host 0.0.0.0 \
      --port "${CLAUSE_PORT:-8000}" \
      --proxy-headers \
      --forwarded-allow-ips "*"
    ;;
  worker)
    exec python -m clauseai.worker
    ;;
  *)
    exec "$@"
    ;;
esac
