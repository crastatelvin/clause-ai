#!/usr/bin/env bash
# Stop the container stack; data volumes stay in the project.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

detect_compose
"${COMPOSE[@]}" -f "$COMPOSE_FILE" down "$@"
