#!/usr/bin/env bash
# Show (and only on request run) the official install command for a runtime.
# Container runtimes are system software; ClauseAI never installs one silently.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

RUNTIME=""
DRY_RUN=0
EXECUTE=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --runtime) RUNTIME="${2:?--runtime needs docker|podman|kiri}"; shift 2 ;;
    --execute) EXECUTE=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
  esac
done

case "$RUNTIME" in
  docker)
    hint="https://docs.docker.com/engine/install/"
    commands=("docker" "apt-get install -y docker.io docker-compose-plugin")
    ;;
  podman)
    hint="https://podman.io/docs/installation"
    commands=("podman" "apt-get install -y podman podman-compose")
    ;;
  kiri)
    hint="https://runkiri.com/download"
    commands=("kiri" "apt install ./kiri_<version>_amd64.deb")
    ;;
  *)
    printf 'usage: install_runtime.sh --runtime docker|podman|kiri [--execute] [--dry-run]\n' >&2
    exit 2
    ;;
esac

printf '[info] %s is system software; %s\n' "$RUNTIME" "$hint"
printf '[info] suggested: %s\n' "${commands[1]}"
if [ "$EXECUTE" -eq 0 ] || [ "$DRY_RUN" -eq 1 ]; then
  printf '[dry] not executing; rerun with --execute to invoke the package manager (may prompt for sudo)\n'
  exit 0
fi
printf '[warn] this may use sudo; ClauseAI itself never does\n' >&2
exec ${commands[1]}
