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

## Live Tier 2 status (v2.0.2)

A live run on **Kiri 0.3.0** (engine 0.3.0, bundled Docker CLI 29.9.2, Compose
v5.8.0, provided on this host outside the repo) succeeded on 2026-12-18:

- `make build-containers` built `clauseai-api`, `clauseai-worker`,
  `clauseai-web`, and `clauseai-ollama` with `kiri build` (`KIRI_NATIVE_BUILD=1`).
- `make up` started all four services; `readyz` returned
  `{"status":"ready","version":"2.0.2","checks":{"database":{"ok":true},"migrations":{"ok":true,"detail":"0002"},"data_dirs":{"ok":true}}}`
  and `http://127.0.0.1:8080/` returned 200.
- `clauseai_backend` is `internal=true`; `api` and `worker` both fail an external
  `1.1.1.1:443` connect with `OSError: [Errno 101] Network is unreachable`, while
  their `127.0.0.1` published ports work from the host (R8 proof).
- Container uid is the host UID (`1000`) from compose `user:
  "${CLAUSE_UID:-1000}"` (image default is 10001), i.e. non-root.
- `scripts/container/verify.sh` ran its live branch (`compose config -q` via
  Kiri), `make container-backup` created a schema-0002 archive, and `make down`
  removed containers and the network.

The live run exposed and fixed a read-only-rootfs bug: Alembic/`paths.ensure()`
needs `/app/.local/logs`, now bind-mounted to `../data/logs` and created in the
API image. Kiri's Compose `buildx` export fails on 0.3.x, so `build.sh`/`up.sh`
use `kiri build` followed by `up -d --no-build` for Kiri only.

Docker and Podman remain static/dry-run only (neither is installed on the
release host, and the sanctioned Podman install failed on a stale package
mirror: 192 pending updates, HTTP 404). See `docs/VERIFICATION.md` ("R5",
"R11").
