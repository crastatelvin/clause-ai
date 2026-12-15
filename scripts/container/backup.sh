#!/usr/bin/env bash
# Back up the container stack: database, blobs, and config live on bind mounts,
# so the host backup script is authoritative. The stack may stay running.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

prepare_dirs
if [ "$DRY_RUN" -eq 1 ]; then
  printf '+ %s create\n' "${ROOT}/scripts/isolated/backup.sh"
  exit 0
fi
"${ROOT}/scripts/isolated/backup.sh" create
