#!/usr/bin/env bash
# Build the API, worker, web, and Ollama images from deploy/.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

detect_compose
"${COMPOSE[@]}" -f "$COMPOSE_FILE" build "$@"
