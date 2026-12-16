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
    # The module exposes a factory, not a module-level app. Only the loopback
    # proxy (uvicorn's default trusted peer) may set X-Forwarded-* at the ASGI
    # layer; the app honors forwarded headers itself when access.trust_proxy is
    # enabled, so do not trust forwarded headers from arbitrary peers.
    exec uvicorn --factory clauseai.api.main:create_app \
      --host 0.0.0.0 \
      --port "${CLAUSE_PORT:-8000}" \
      --proxy-headers
    ;;
  worker)
    exec python -m clauseai.worker
    ;;
  *)
    exec "$@"
    ;;
esac
