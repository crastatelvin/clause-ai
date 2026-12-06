#!/usr/bin/env bash
# Local backup / restore / delete-all. No sudo, no network.
#
#   ./scripts/isolated/backup.sh                  # create backups/clauseai-<ts>.tar.gz
#   ./scripts/isolated/backup.sh list
#   ./scripts/isolated/backup.sh restore clauseai-<ts>.tar.gz --yes
#   ./scripts/isolated/backup.sh delete-all --yes
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT}/scripts/isolated/env.sh"

PY="${CLAUSE_HOME}/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "backup: ${PY} is missing; run ./scripts/isolated/bootstrap_tools.sh" >&2
  exit 2
fi

if [ "$#" -eq 0 ]; then
  set -- create
fi

exec "$PY" -m clauseai.backup_cli --root "$CLAUSE_HOME" "$@"
