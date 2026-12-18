#!/usr/bin/env bash
# Show (and only on request run) the official install command for a runtime.
# Container runtimes are system software; ClauseAI never installs one silently.
set -euo pipefail
# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/runtime.sh"

RUNTIME=""
PACKAGE=""
DRY_RUN=0
EXECUTE=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --runtime) RUNTIME="${2:?--runtime needs docker|podman|kiri}"; shift 2 ;;
    --package) PACKAGE="${2:?--package needs a path}"; shift 2 ;;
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
    printf 'usage: install_runtime.sh --runtime docker|podman|kiri [--package PATH] [--execute] [--dry-run]\n' >&2
    exit 2
    ;;
esac

# Pick the host package manager (apt-get, dnf, pacman).
if command -v apt-get >/dev/null 2>&1; then
  PM="apt"
elif command -v dnf >/dev/null 2>&1; then
  PM="dnf"
elif command -v pacman >/dev/null 2>&1; then
  PM="pacman"
else
  printf '[fail] no supported package manager (apt-get, dnf, pacman) found; see %s\n' "$hint" >&2
  exit 2
fi

# `sudo` is only invoked with --execute and never by the app. Kiri packages
# are downloaded by the user from the vendor; the placeholder path is never
# executed, and without --package we only print the download instruction.
commands=()
if [ "$RUNTIME" = "kiri" ]; then
  if [ -z "$PACKAGE" ]; then
    printf '[info] kiri is system software; download it from %s\n' "$hint"
    case "$PM" in
      apt) install_hint="sudo apt install ./kiri_<version>_amd64.deb" ;;
      dnf) install_hint="sudo dnf install ./kiri-<version>.x86_64.rpm" ;;
      pacman) install_hint="sudo pacman -U ./kiri-<version>.pkg.tar.zst" ;;
    esac
    printf '[info] then install with: %s\n' "$install_hint"
    printf '[dry] no download or install was executed; rerun with --package PATH --execute to install a downloaded package\n'
    exit 0
  fi
  if [ ! -f "$PACKAGE" ]; then
    printf '[fail] package not found: %s\n' "$PACKAGE" >&2
    exit 2
  fi
  case "$PM" in
    apt) commands=(sudo apt install "$PACKAGE") ;;
    dnf) commands=(sudo dnf install -y "$PACKAGE") ;;
    pacman) commands=(sudo pacman -U --noconfirm "$PACKAGE") ;;
  esac
elif [ "$RUNTIME" = "docker" ]; then
  case "$PM" in
    apt) commands=(sudo apt-get install -y docker.io docker-compose-plugin) ;;
    dnf) commands=(sudo dnf install -y docker docker-compose-plugin) ;;
    pacman) commands=(sudo pacman -S --needed --noconfirm docker docker-compose) ;;
  esac
else
  case "$PM" in
    apt) commands=(sudo apt-get install -y podman podman-compose) ;;
    dnf) commands=(sudo dnf install -y podman podman-compose) ;;
    pacman) commands=(sudo pacman -S --needed --noconfirm podman podman-compose) ;;
  esac
fi

printf '[info] %s is system software; %s\n' "$RUNTIME" "$hint"
printf '[info] suggested: %s\n' "${commands[*]}"
if [ "$EXECUTE" -eq 0 ] || [ "$DRY_RUN" -eq 1 ]; then
  printf '[dry] not executing; rerun with --execute to invoke the package manager (may prompt for sudo)\n'
  exit 0
fi
printf '[warn] running the package manager with sudo (the only sanctioned system install)\n' >&2
exec "${commands[@]}"
