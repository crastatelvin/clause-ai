#!/usr/bin/env bash
# Detect a usable container runtime and compose command.
#
# Order: CLAUSE_CONTAINER_RUNTIME, Docker, Kiri, Podman. Kiri is beta; it is
# treated as a Docker-compatible CLI with its own compose subcommand.
#
# Usage: detect.sh [--json|--shell]
#   --json   {"runtime": "...", "bin": "...", "version": "...", ...}
#   --shell  sourced assignments: CLAUSE_RUNTIME, CLAUSE_COMPOSE
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MODE="json"
[ "${1:-}" = "--shell" ] && MODE="shell"

runtime=""
bin=""
version=""
rootless="false"
reason=""

valid() {
  case "$1" in
    docker) command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 ;;
    kiri) command -v kiri >/dev/null 2>&1 && kiri info >/dev/null 2>&1 ;;
    podman) command -v podman >/dev/null 2>&1 && podman info >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}

try() {
  local name="$1"
  if valid "$name"; then
    runtime="$name"
    bin="$(command -v "$name")"
    version="$("$name" version 2>/dev/null | head -n 1)"
    if [ "$name" = "podman" ]; then
      rootless="$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null || printf false)"
    fi
    return 0
  fi
  return 1
}

if [ -n "${CLAUSE_CONTAINER_RUNTIME:-}" ]; then
  requested="$CLAUSE_CONTAINER_RUNTIME"
  if ! valid "$requested"; then
    case "$requested" in
      kiri) reason="Kiri is not installed or its daemon is not answering 'kiri info'; install it from runkiri.com/download (beta)" ;;
      docker) reason="Docker is not installed or 'docker info' fails; install Docker Engine or set CLAUSE_CONTAINER_RUNTIME=podman" ;;
      podman) reason="Podman is not installed or rootless setup is incomplete; install Podman and run 'podman info'" ;;
      *) reason="unknown CLAUSE_CONTAINER_RUNTIME=$requested (expected docker, kiri, or podman)" ;;
    esac
    if [ "$MODE" = "shell" ]; then
      printf 'CLAUSE_RUNTIME=""\nCLAUSE_COMPOSE=()\n'
      printf '[fail] %s\n' "$reason" >&2
    else
      printf '{"runtime": null, "bin": null, "version": null, "compose": null, "error": "%s"}\n' "$reason"
    fi
    exit 1
  fi
  try "$requested"
else
  try docker || try kiri || try podman || true
  [ -n "$runtime" ] || reason="no container runtime found; install Docker, Podman, or Kiri (beta), or set CLAUSE_CONTAINER_RUNTIME"
fi

if [ -z "$runtime" ]; then
  if [ "$MODE" = "shell" ]; then
    printf 'CLAUSE_RUNTIME=""\nCLAUSE_COMPOSE=()\n'
    printf '[fail] %s\n' "$reason" >&2
  else
    printf '{"runtime": null, "bin": null, "version": null, "compose": null, "error": "%s"}\n' "$reason"
  fi
  exit 1
fi

case "$runtime" in
  docker) compose="docker compose" ;;
  podman) compose="podman compose" ;;
  kiri) compose="kiri compose" ;;
esac

if [ "$MODE" = "shell" ]; then
  printf 'CLAUSE_RUNTIME=%q\n' "$runtime"
  printf 'CLAUSE_BIN=%q\n' "$bin"
  printf 'CLAUSE_VERSION=%q\n' "$version"
  printf 'CLAUSE_ROOTLESS=%q\n' "$rootless"
  printf 'CLAUSE_COMPOSE=(%s %s)\n' "${compose%% *}" "${compose##* }"
  if [ "$runtime" = "kiri" ]; then printf 'export DOCKER_CONTEXT=kiri\n'; fi
else
  printf '{"runtime": "%s", "bin": "%s", "version": "%s", "compose": "%s", "context": "%s", "rootless": %s}\n' \
    "$runtime" "$bin" "$version" "$compose" "$([ "$runtime" = kiri ] && printf kiri || printf default)" "$rootless"
fi
