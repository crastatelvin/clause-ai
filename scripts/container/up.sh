#!/usr/bin/env bash
# Start the hardened stack, wait for health, and print the published URLs.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

DRY_RUN=0
NO_BUILD=0
WAIT_SECONDS="${CLAUSE_WAIT_SECONDS:-180}"
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --no-build) NO_BUILD=1 ;;
    -h|--help) sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

detect_compose || exit 1
prepare_dirs
export CLAUSE_UID="${CLAUSE_UID:-$(id -u)}"
export CLAUSE_GID="${CLAUSE_GID:-$(id -g)}"

if [ "${CLAUSE_RUNTIME:-}" = "kiri" ]; then
  # Compose `--build` on Kiri 0.3.x fails during buildx image export; build
  # with `kiri build` first and let Compose only create/start containers.
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '+ %s -f %s config -q\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
    if [ "$NO_BUILD" -eq 0 ]; then
      "${ROOT}/scripts/container/build.sh" --dry-run
    fi
    printf '+ %s -f %s up -d --no-build\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
    printf '# then wait up to %ss for http://127.0.0.1:8000/api/v1/readyz\n' "$WAIT_SECONDS"
    exit 0
  fi
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" config -q
  if [ "$NO_BUILD" -eq 0 ]; then
    "${ROOT}/scripts/container/build.sh"
  fi
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d --no-build
else
  build_flag="--build"
  [ "$NO_BUILD" -eq 1 ] && build_flag=""
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '+ %s -f %s config -q\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE"
    printf '+ %s -f %s up -d %s\n' "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE" "$build_flag"
    printf '# then wait up to %ss for http://127.0.0.1:8000/api/v1/readyz\n' "$WAIT_SECONDS"
    exit 0
  fi
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" config -q
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d $build_flag
fi

printf 'waiting for API readiness'
deadline=$((SECONDS + WAIT_SECONDS))
while [ "$SECONDS" -lt "$deadline" ]; do
  if curl -fsS --max-time 2 http://127.0.0.1:8000/api/v1/readyz >/dev/null 2>&1; then
    printf '\n[ok] api ready at http://127.0.0.1:8000\n'
    printf '[ok] web at http://127.0.0.1:8080\n'
    exit 0
  fi
  printf '.'
  sleep 2
done
printf '\n[fail] API did not become ready in %ss\n' "$WAIT_SECONDS" >&2
printf '       inspect: %s -f %s ps && %s -f %s logs api\n' \
  "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE" "$CLAUSE_CONTAINER_BIN compose" "$COMPOSE_FILE" >&2
exit 1
