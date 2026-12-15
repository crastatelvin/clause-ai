#!/usr/bin/env bash
# Start the hardened stack and wait for the API readiness probe.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

detect_compose
prepare_dirs
export CLAUSE_UID="${CLAUSE_UID:-$(id -u)}"
export CLAUSE_GID="${CLAUSE_GID:-$(id -g)}"

"${COMPOSE[@]}" -f "$COMPOSE_FILE" config -q
"${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d --build

printf 'waiting for API readiness'
for _ in $(seq 1 60); do
  if curl -fsS --max-time 2 http://127.0.0.1:8000/api/v1/readyz >/dev/null 2>&1; then
    printf '\n[ok] api ready at http://127.0.0.1:8000\n'
    printf '[ok] web at http://127.0.0.1:8080\n'
    exit 0
  fi
  printf '.'
  sleep 2
done
printf '\n[fail] API did not become ready; inspect with %s -f %s logs\n' "${COMPOSE[*]}" "$COMPOSE_FILE" >&2
exit 1
