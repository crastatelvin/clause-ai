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
  docker) hint="docs.docker.com/engine/install" ;;
  podman) hint="podman.io/docs/installation" ;;
  kiri) hint="runkiri.com/download" ;;
  *)
    printf 'usage: install_runtime.sh --runtime docker|podman|kiri [--execute] [--dry-run]\n' >&2
    exit 2
    ;;
esac

# Pick the host package manager. Kiri ships vendor packages; the others use
# distro packages. `sudo` is only invoked with --execute and never by the app.
commands=()
if [ "$RUNTIME" = "kiri" ]; then
  commands=("sudo apt install ./kiri_<version>_amd64.deb")
elif command -v apt-get >/dev/null 2>&1; then
  if [ "$RUNTIME" = "docker" ]; then
    commands=(sudo apt-get install -y docker.io docker-compose-plugin)
  else
    commands=(sudo apt-get install -y podman podman-compose)
  fi
elif command -v dnf >/dev/null 2>&1; then
  if [ "$RUNTIME" = "docker" ]; then
    commands=(sudo dnf install -y docker docker-compose-plugin)
  else
    commands=(sudo dnf install -y podman podman-compose)
  fi
elif command -v pacman >/dev/null 2>&1; then
  if [ "$RUNTIME" = "docker" ]; then
    commands=(sudo pacman -S --needed --noconfirm docker docker-compose)
  else
    commands=(sudo pacman -S --needed --noconfirm podman podman-compose)
  fi
else
  printf '[fail] no supported package manager (apt-get, dnf, pacman) found; see %s\n' "$hint" >&2
  exit 2
fi

printf '[info] %s is system software; %s\n' "$RUNTIME" "$hint"
printf '[info] suggested: %s\n' "${commands[*]}"
if [ "$EXECUTE" -eq 0 ] || [ "$DRY_RUN" -eq 1 ]; then
  printf '[dry] not executing; rerun with --execute to invoke the package manager (may prompt for sudo)\n'
  exit 0
fi
printf '[warn] running the package manager with sudo (the only sanctioned system install)\n' >&2
exec "${commands[@]}"
