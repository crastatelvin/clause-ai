#!/usr/bin/env bash
# Container diagnostics: runtime, daemon, compose config, ports, and disk.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

JSON=0
[ "${1:-}" = "--json" ] && JSON=1

"${ROOT}/.venv/bin/python" "${ROOT}/scripts/container/validate.py" >/dev/null || {
  printf '[fail] static container contract failed; run scripts/container/verify.sh\n' >&2
  exit 1
}

if ! detect_compose 2>/dev/null; then
  message="no container runtime available; install Docker, Podman, or Kiri (beta)"
  if [ "$JSON" -eq 1 ]; then
    printf '{"ok": false, "error": "%s"}\n' "$message"
  else
    printf '[fail] %s\n' "$message" >&2
  fi
  exit 1
fi

if ! "${COMPOSE[@]}" -f "$COMPOSE_FILE" config -q 2>/dev/null; then
  if [ "$JSON" -eq 1 ]; then
    printf '{"ok": false, "error": "compose config failed", "runtime": "%s"}\n' "$CLAUSE_RUNTIME"
  else
    printf '[fail] compose config failed\n' >&2
  fi
  exit 1
fi

disk="$(df -Pk "$ROOT" | awk 'NR==2 {printf "%.1f", $4/1048576}')"
if [ "$JSON" -eq 1 ]; then
  printf '{"ok": true, "runtime": "%s", "bin": "%s", "version": "%s", "rootless": %s, "compose_ok": true, "disk_free_gb": %s}\n' \
    "$CLAUSE_RUNTIME" "$CLAUSE_BIN" "$CLAUSE_VERSION" "${CLAUSE_ROOTLESS:-false}" "$disk"
else
  printf 'runtime    %s (%s)\n' "$CLAUSE_RUNTIME" "$CLAUSE_VERSION"
  printf 'binary     %s\n' "$CLAUSE_BIN"
  printf 'rootless   %s\n' "${CLAUSE_ROOTLESS:-false}"
  printf 'compose    ok\n'
  printf 'disk       %s GB free\n' "$disk"
fi
