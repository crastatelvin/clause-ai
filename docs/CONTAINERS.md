# Containers (Tier 2)

`deploy/compose.yaml` runs the same four processes as the local setup:

| Service | Image | Published | Networks |
| --- | --- | --- | --- |
| `web` | `deploy/Dockerfile.web` | `127.0.0.1:8080` | backend (internal) |
| `api` | `deploy/Dockerfile.api` | `127.0.0.1:8000` | backend (internal) |
| `worker` | `deploy/Dockerfile.api` | none | backend |
| `ollama` | `deploy/Dockerfile.ollama` | none | backend |

## Hardening

- Every service has a read-only root filesystem, drops `ALL` capabilities,
  sets `no-new-privileges`, and mounts `noexec` tmpfs where it writes.
- Only loopback addresses are published. Every service (including `api` and
  `web`) attaches only to the `internal` backend network, which has no route
  off the host, so none of them can reach the internet.
- Images run as non-root users: `10001` for the engine, `101` for nginx.
  Compose borrows the host UID/GID for the engine so it can read the
  project-local `data/` directory.
- Secrets are not baked into images. Runtime settings are stored in the
  mounted database; `CLAUSE_BOOTSTRAP_TOKEN` is optional and passed by the
  environment.

## Commands

```bash
make verify-containers   # static contract; compose config -q when available
make build-containers
make up                  # build, start, wait for /api/v1/readyz
make down                # stop; data stays in data/
```

`make verify-containers` always runs the static contract. When a runtime exists
(`docker compose`, `podman compose`, or `kiri compose`) it also validates the
file with `config -q`. On hosts without any runtime the static check is the
reproducible evidence; the image build itself was not executed there.

## Live Tier 2 status (v2.0.1)

No live container run has been recorded. The release host has no container
runtime; the sanctioned `install_runtime.sh --runtime podman --execute` resolved
to `sudo pacman -S --needed --noconfirm podman podman-compose` and failed
because the host's package database is stale (192 pending updates; the mirror
returns HTTP 404 for `python-protobuf` and `passt`). A full system upgrade was
not performed. See `docs/VERIFICATION.md` ("R5") for the exact output. Until a
runtime is available, `make up` is verified only through dry-run/parity tests
and the static contract.
