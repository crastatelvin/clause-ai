# Container Deployment — Docker, Kiri, Podman

> OS-level isolation runs ClauseAI in containers on the host kernel. It is an
> **explicit, opt-in exception** to the "no system-wide installs" rule: the
> container runtime itself must be installed at OS level. Nothing else is.

Two deployment tiers exist and they are independent:

| Tier | Isolation | Install footprint |
|---|---|---|
| **Tier 1 — project-local** | paths/processes only | zero system-wide |
| **Tier 2 — containers** | namespaces, cgroups, read-only rootfs | one container runtime |

Tier 1 is the default and always works. Tier 2 is what this document covers.

---

## 1. Supported runtimes

| Runtime | Linux support | Notes |
|---|---|---|
| **Docker Engine** | native | reference implementation; rootful or rootless |
| **Kiri** | native, no VM | Rust, Apache-2.0, Docker-CLI/Compose/Engine-API compatible, beta |
| **Podman** | native, rootless | daemonless, Compose via `podman compose` |

All three consume the same `deploy/compose.yaml` and the same two images. The
application does not know which one is running.

### 1.1 Kernel requirements

- Linux ≥ 5.15 (cgroup v2 recommended), x86_64 or aarch64.
- User namespaces enabled for rootless/rootless-Kiri.
- ~10–20 GB free for images, models, and data.
- No GPU required. NVIDIA passthrough is optional (see §8).

### 1.2 Auto-detection

`scripts/container/detect.sh` picks the runtime in this order:

1. `CLAUSE_CONTAINER_RUNTIME` if set (`docker`, `kiri`, `podman`).
2. `docker` binary that answers `docker info`.
3. `kiri` binary that answers `kiri info`.
4. `podman` binary that answers `podman info`.

`detect.sh --json` prints `{runtime, bin, version, compose, context}`; the
container scripts source `--shell` output. Nothing is installed and no file is
written by detection. If `CLAUSE_CONTAINER_RUNTIME` names a runtime that is
missing, detection exits 1 with an install hint instead of silently falling
back.

### 1.3 Podman rootless

```bash
podman info --format '{{.Host.Security.Rootless}}'   # true
export CLAUSE_CONTAINER_RUNTIME=podman
make up
```

- Compose must be available as `podman compose`; install `podman-compose` or
  `docker-compose` and check `podman compose version`.
- Rootless Podman maps the invoking UID to the container user. Compose sets
  `user: "${CLAUSE_UID}:${CLAUSE_GID}"`, so `data/` stays owned by you; nothing
  is chowned to root.
- On an SELinux host, `scripts/container/runtime.sh` exports
  `CLAUSE_VOLUME_SUFFIX=:Z` when `getenforce` reports `Enforcing`; the compose
  volumes append it. Set `CLAUSE_VOLUME_SUFFIX=` to override.
- The Podman socket is `$XDG_RUNTIME_DIR/podman/podman.sock`; the scripts use
  the CLI, not a hard-coded socket. If `DOCKER_HOST` is set, leave it pointing
  at the user socket.
- Subordinate UIDs must exist (`/etc/subuid`), which `podman` prints on
  `podman info`. Containers still run non-root inside the namespace.

---

## 2. Kiri specifics

Kiri (`github.com/libracoder/kiri`, `runkiri.com`) is a Docker-compatible
runtime written in Rust. On Linux it runs the daemon on the host kernel — no VM.

### 2.1 What works unchanged

- `docker` CLI, `docker compose`, `docker buildx` — Kiri ships its own and adds
  a `kiri` docker context.
- Dockerfiles, Compose files, OCI images, Docker Hub, `ghcr.io`.
- Docker Engine API, so healthchecks and tooling behave normally.
- `kiri run`, `kiri ps`, `kiri compose`. ClauseAI never calls the sharing
  command that publishes a container through the vendor cloud;
  `scripts/isolated/verify_isolation.sh` fails if it appears in `scripts/` or
  `deploy/`.

### 2.2 Install (explicit exception)

Kiri is beta. Pin a known 0.3.x release for a deployment and do not update it
mid-release; the compose file and detection are tested against that line.
Installation uses the OS package manager — the one sanctioned system-wide
install:

```bash
# Debian/Ubuntu — download the .deb from runkiri.com/download, then:
sudo apt install ./kiri_<version>_amd64.deb

# Fedora/RHEL — download the .rpm, then:
sudo dnf install ./kiri-<version>.x86_64.rpm
```

On Linux, Kiri installs a systemd service for its daemon. That is expected and
is part of the runtime install, not of ClauseAI. ClauseAI never installs a unit.

Verify:

```bash
kiri version
docker context ls          # expect a kiri context
docker info | head
```

### 2.3 Running ClauseAI on Kiri

```bash
export CLAUSE_CONTAINER_RUNTIME=kiri
./scripts/container/up.sh          # or: make up
docker compose -f deploy/compose.yaml ps
```

If the `docker` CLI is pointed at another engine, force the context:

```bash
docker context use kiri
# or prefix every command:
kiri compose -f deploy/compose.yaml up -d
```

The scripts ask `scripts/container/detect.sh` for a runtime and then run
`kiri compose` (or `docker compose` / `podman compose`) against the same
`deploy/compose.yaml`; no file changes are needed per runtime.

### 2.4 Kiri caveats

- Beta: pin a version and re-test upgrades; keep Docker or Podman installed as a
  fallback while evaluating.
- `kiri share` publishes a container to the internet through `runkiri.cloud`.
  ClauseAI must never call it; `verify_isolation.sh` greps for `kiri share` and
  fails if found in scripts.
- If Kiri's daemon is stopped, the API returns `PROVIDER_UNAVAILABLE`; the UI
  shows the exact `kiri` start command.

---

## 3. Images

### 3.1 `deploy/Dockerfile.api`

Single-stage Debian slim image used for both `api` and `worker`:

- Base: `python:3.12-slim-bookworm` (build stage alias `base`).
- User: `clause`, uid/gid `10001`; `CLAUSE_HOME=/app`, `PYTHONDONTWRITEBYTECODE=1`,
  `PYTHONUNBUFFERED=1`, `PIP_NO_CACHE_DIR=1`.
- Copies only `engine/`, `config/`, `sample_docs/`, and
  `deploy/container/api-entrypoint.sh` (to `/usr/local/bin/clause-entrypoint`).
- Installs the engine with the runtime extras:
  `python -m pip install "/app/engine[api,parsing,exports,mcp,crypto]"`.
- Creates `/app/data` and `/app/backups` owned by `10001:10001`.
- `EXPOSE 8000`; healthcheck calls `GET /api/v1/readyz` with Python `urllib`
  (interval 30 s, start period 20 s).
- `ENTRYPOINT ["/usr/local/bin/clause-entrypoint"]`, `CMD ["api"]`.

The entrypoint requires `/app/data` to be writable, runs
`alembic -c engine/alembic.ini upgrade head`, then:

- `api` → `uvicorn --factory clauseai.api.main:create_app --host 0.0.0.0
  --port ${CLAUSE_PORT:-8000} --proxy-headers`. The module has no module-level
  `app`; `create_app` is the factory. Uvicorn trusts forwarded headers only from
  loopback; the application itself honors `X-Forwarded-*` when
  `access.trust_proxy` is enabled.
- `worker` → `python -m clauseai.worker`.
- anything else → `exec "$@"`.

### 3.2 `deploy/Dockerfile.web`

Two stages:

- Build: `node:22-alpine`, `pnpm@10.15.0` installed globally, copies
  `web/package.json` and `web/pnpm-lock.yaml`, runs `pnpm install
  --frozen-lockfile`, then copies only `index.html`, `vite.config.ts`,
  `tsconfig.json`, and `src/`, and runs `pnpm build`.
- Runtime: `nginxinc/nginx-unprivileged:1.27-alpine`, `USER 101:101`, copies
  `deploy/nginx.conf` and the built `dist/` to `/usr/share/nginx/html`.
- `EXPOSE 8080`; healthcheck uses `wget --spider http://127.0.0.1:8080/`
  (interval 30 s, start period 10 s).

`deploy/nginx.conf` listens on 8080 (unprivileged), serves the SPA with
`try_files`, caches `/assets/` immutably, sends security headers including a
self-only CSP, and proxies `/api/` to `http://api:8000` with buffering and
caching off for SSE chat. There is no `/healthz` route in the image.

### 3.3 `deploy/Dockerfile.ollama`

`FROM ollama/ollama:0.5.13` with `OLLAMA_MODELS=/models` and
`OLLAMA_HOST=0.0.0.0:11435`, `EXPOSE 11435`, and an `ollama list` healthcheck.
Compose runs it as the invoking UID/GID so the project-local model bind mount
is writable; it is never published on the host.

---

## 4. Compose topology

`deploy/compose.yaml` (build context `..`, the repository root, filtered by
`.dockerignore`):

```yaml
name: clauseai
x-hardening: &hardening
  read_only: true
  cap_drop: ["ALL"]
  security_opt: ["no-new-privileges:true"]

services:
  ollama:
    <<: *hardening
    build: { context: .., dockerfile: deploy/Dockerfile.ollama }
    user: "${CLAUSE_UID:-1000}:${CLAUSE_GID:-1000}"
    environment: { HOME: /tmp }
    volumes: ["../data/ollama:/models${CLAUSE_VOLUME_SUFFIX:-}"]
    tmpfs: ["/tmp:rw,noexec,nosuid,size=256m"]
    networks: [backend]                       # no ports
    healthcheck: ["CMD-SHELL", "ollama list >/dev/null || exit 1"]

  api:
    <<: *hardening
    build: { context: .., dockerfile: deploy/Dockerfile.api }
    user: "${CLAUSE_UID:-1000}:${CLAUSE_GID:-1000}"
    command: ["api"]
    environment:
      CLAUSE_HOME: /app
      CLAUSE_OLLAMA_URL: http://ollama:11435
      CLAUSE_OFFLINE: "0"      # egress is blocked by backend: internal: true
      CLAUSE_BOOTSTRAP_TOKEN: "${CLAUSE_BOOTSTRAP_TOKEN:-}"
    volumes:
      - ../data:/app/data${CLAUSE_VOLUME_SUFFIX:-}
      - ../backups:/app/backups${CLAUSE_VOLUME_SUFFIX:-}
      - ../data/logs:/app/.local/logs${CLAUSE_VOLUME_SUFFIX:-}
    tmpfs: ["/tmp:rw,noexec,nosuid,size=64m"]
    ports: ["127.0.0.1:8000:8000"]
    networks: [backend]
    depends_on: { ollama: { condition: service_healthy } }
    healthcheck: GET http://127.0.0.1:8000/api/v1/readyz

  worker:
    <<: *hardening
    build: { context: .., dockerfile: deploy/Dockerfile.api }
    user: "${CLAUSE_UID:-1000}:${CLAUSE_GID:-1000}"
    command: ["worker"]
    environment:
      CLAUSE_HOME: /app
      CLAUSE_OLLAMA_URL: http://ollama:11435
      CLAUSE_OFFLINE: "0"      # worker has only the internal backend network
    volumes:
      - ../data:/app/data${CLAUSE_VOLUME_SUFFIX:-}
      - ../backups:/app/backups${CLAUSE_VOLUME_SUFFIX:-}
      - ../data/logs:/app/.local/logs${CLAUSE_VOLUME_SUFFIX:-}
    tmpfs: ["/tmp:rw,noexec,nosuid,size=64m"]
    networks: [backend]        # no ports
    depends_on: { ollama: { condition: service_healthy } }

  web:
    build: { context: .., dockerfile: deploy/Dockerfile.web }
    user: "101:101"
    read_only: true
    cap_drop: ["ALL"]
    security_opt: ["no-new-privileges:true"]
    ports: ["127.0.0.1:8080:8080"]
    tmpfs:
      - /tmp:rw,noexec,nosuid,size=32m
      - /var/cache/nginx:rw,noexec,nosuid,size=32m
      - /var/run:rw,noexec,nosuid,size=8m
    networks: [backend]
    depends_on: { api: { condition: service_healthy } }

networks:
  backend: { internal: true } # the only network; no route off the host
```

Notes:

- `backend` is the only network and is `internal: true`. Every service attaches
  only to it; `ollama` and `worker` publish no ports, while `api` and `web`
  publish on `127.0.0.1` only. The static contract requires every service to
  have at least one network and every attached network to be internal.
- Because the model URL is the compose service name `http://ollama:11435`
  (not a loopback address), `api` and `worker` set `CLAUSE_OFFLINE: "0"`.
  `offline: true` remains the default in `config/app.yaml`; here egress is
  blocked by the internal network and the override is allowed only on services
  whose networks are all internal, enforced by `scripts/container/validate.py`.
- State lives on bind mounts inside the repository: `../data:/app/data`,
  `../backups:/app/backups`, `../data/logs:/app/.local/logs` (the engine's
  `.local/logs` directory, needed on a read-only rootfs), and
  `../data/ollama:/models` (no named volume).
  On SELinux hosts `scripts/container/runtime.sh` exports
  `CLAUSE_VOLUME_SUFFIX=:Z` when `getenforce` reports `Enforcing`.
- The API uses the pre-baked config in the image; runtime settings overrides
  live in the SQLite database under `data/`. `CLAUSE_DATA_DIR` is not read by
  the engine (`load_settings` ignores it). `CLAUSE_CONFIG_DIR` is read by
  `SettingsLoader` as a config-directory override, but the compose services do
  not set it; they rely on `/app/config` baked into the image.
- Read-only root filesystems, dropped capabilities, `no-new-privileges`, and
  `noexec` tmpfs apply to every service. No service is privileged, uses host
  networking, or mounts the container socket.
- `CLAUSE_UID`/`CLAUSE_GID` default to the invoking user (compose passes them
  through `user:`), so files in `data/` stay owned by that user.

### 4.1 Host-provider variant (breaks internal-only isolation)

The default compose file attaches every service to the internal `backend`
network. A host Ollama reached through `host.docker.internal` lives outside that
network, so **the host-provider variant is not compatible with the
internal-only contract** and `scripts/container/validate.py` will reject it.
For an isolated deployment, keep the bundled `ollama` service.

If you accept the weaker guarantee (the engine containers regain outbound
access to reach the host), the change is: remove the `ollama` service and the
`depends_on: ollama` blocks from `api` and `worker`, add a non-internal network
(for example `hostnet: {}`) to `networks:`, attach `api` and `worker` to it, and
set:

```yaml
    extra_hosts: ["host.docker.internal:host-gateway"]
    environment:
      CLAUSE_OLLAMA_URL: http://host.docker.internal:11435
      CLAUSE_OFFLINE: "0"    # host.docker.internal is not loopback
```

`web` can remain on `backend` only; it reaches the API through `backend`. On
Linux `network_mode: host` also works but removes network isolation entirely.

### 4.2 GPU

CPU is the default and needs nothing extra. For NVIDIA:

```bash
sudo nvidia-ctk runtime configure --runtime=docker   # host runtime config
```

and add to the `ollama` service:

```yaml
    deploy:
      resources:
        reservations:
          devices:
            - { driver: nvidia, count: all, capabilities: [gpu] }
```

Kiri and Podman accept the same device reservation syntax; if it fails, keep
Ollama on the host instead.

---

## 5. Commands

```bash
# one-time
./scripts/container/install_runtime.sh --runtime kiri --dry-run
./scripts/container/install_runtime.sh --runtime kiri --execute   # may sudo
make build-containers

# lifecycle
make up            # build if needed, start, wait for /api/v1/readyz
make down
make ps
make logs ARGS="api --tail 100"
make shell ARGS=api
make container-doctor
make verify-containers

# data
make container-backup   # data/ + config/ -> backups/clauseai-<ts>.tar.gz
make restore FILE=backups/clauseai-....tar.gz
```

`build.sh`, `up.sh`, `down.sh`, `ps.sh`, `logs.sh`, `shell.sh`, `backup.sh`,
and `install_runtime.sh` accept `--dry-run` and print the command they would
run. `verify.sh`, `doctor.sh`, `status.sh`, and `verify_isolation.sh` do not;
they only inspect or validate. Without a runtime, the lifecycle scripts exit 1
with an install hint instead of falling back silently. On first launch the web
UI asks for the admin account at `/first-run`.

### 5.1 Reverse proxy / TLS

For LAN use, terminate TLS in front of `web` (Caddy, nginx, Traefik) and set:

```bash
CLAUSE_TRUST_PROXY=1
CLAUSE_ALLOWED_HOSTS=clauseai.lan,10.0.0.5
CLAUSE_ALLOWED_ORIGINS=https://clauseai.lan
```

The API only trusts `X-Forwarded-*` when `CLAUSE_TRUST_PROXY=1`. Cookies get
`Secure` automatically when the request scheme is https.

---

## 6. Health, readiness, and startup order

| Service | Endpoint | Meaning |
|---|---|---|
| web | `GET /` | unprivileged nginx serves the SPA |
| api | `GET /api/v1/healthz` | returns only `{status, version}`; process up |
| api | `GET /api/v1/readyz` | returns only `ready` or `not_ready`; DB reachable, migrations applied, data dirs writable. Provider state is not part of readiness; inspect `/api/v1/providers` and `/api/v1/health/providers` (network probes use `/api/v1/providers/{id}/test`). |
| ollama | `ollama list` | daemon up (port 11435 inside `backend`) |

Startup order is enforced by `depends_on: condition: service_healthy`. The API
still starts if the provider is down: `readyz` only reports database, migration,
and data-dir state, never `degraded`. Check `/api/v1/models` or
`/api/v1/health/providers` for provider health; the UI can still show onboarding
and rules-only analysis.

---

## 7. Data and backups

| Path | Contents | Backup |
|---|---|---|
| `./data/clauseai.db` | all metadata, users, analyses | yes |
| `./data/blobs/` | uploaded documents | yes |
| `./data/onboarding.json` | setup state | yes |
| `./config/` | `app.yaml` and `models.yaml` only | yes |
| `engine/clauseai/rules/*.yaml` | rule packs (shipped with the engine) | no (in code) |
| `./data/ollama/` (bind mount `../data/ollama:/models`) | model weights | no (re-pull) |

`make backup` uses SQLite’s backup API (not a raw copy) so WAL is consistent,
then archives blobs and config. Restore stops services, verifies the archive
manifest and checksums, replaces, and runs migrations.

---

## 8. Isolation verification (Tier 2)

`scripts/container/verify.sh` does not need a running stack. It runs two
layers:

1. **Static contract** — `scripts/container/validate.py` parses
   `deploy/compose.yaml`, the Dockerfiles, the nginx config, and the API
   entrypoint, and fails when any of these drift:
   - every service has a non-root `user:`, `read_only: true`, `cap_drop:
     ["ALL"]`, `no-new-privileges`, and `noexec` tmpfs;
   - no service is `privileged`, uses host networking, host pid/ipc/uts/cgroup
     namespaces, or declares devices;
   - no mount references a container socket or escapes the repository;
   - published ports start with `127.0.0.1:`; `worker` and `ollama` publish
     none; every service has at least one network and every attached network
     has `internal: true`;
   - each Dockerfile declares a healthcheck and a non-root user (the API
     image's `USER 10001`, the web image's `USER 101:101`);
   - the API entrypoint's uvicorn target is `--factory` with an importable
     callable `clauseai.api.main:create_app`;
   - `SettingsLoader` loads successfully for `api` and `worker` using each
     service's exact compose environment against a temporary config root.
2. **Compose syntax** — when a runtime is available,
   `detect.sh` selects `docker compose`, `podman compose`, or `kiri compose`
   and `verify.sh` also runs `config -q`. Without a runtime it prints
   `[skip] no container runtime; static contract only`.

No live container assertions are scripted in `verify.sh`. The live checks
listed below are what a Tier 2 run must execute (R5 in
`IMPLEMENTATION_CHECKLIST.md`); they have not been run on a host without a
runtime:

```bash
# published ports are loopback only
docker compose -f deploy/compose.yaml ps --format json

# api runs as uid 10001, not root
docker compose -f deploy/compose.yaml exec -T api id -u

# data resolves inside the repository on the host
docker compose -f deploy/compose.yaml exec -T api python -c \
  "import os; print(os.path.realpath('/app/data'))"
realpath data

# worker has no egress off the internal network
docker compose -f deploy/compose.yaml exec -T worker python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), timeout=2)"
# expected: OSError / network unreachable
```

---

## 9. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `docker: command not found` | runtime not installed | run `install_runtime.sh` |
| `permission denied /var/run/docker.sock` | user not in `docker` group | use rootless Docker or `sudo usermod -aG docker $USER` (one-time) |
| Kiri context not used | another context active | `docker context use kiri` or `CLAUSE_CONTAINER_RUNTIME=kiri` |
| Kiri daemon stopped | service inactive | `sudo systemctl start kiri` (installed by Kiri) |
| `api` unhealthy | bind mount not writable by the container user | containers run as `${CLAUSE_UID:-1000}:${CLAUSE_GID:-1000}` (the invoking user); `chmod 0700 data backups` and keep them owned by that uid/gid |
| `ollama` unhealthy | model volume empty | `docker compose exec ollama ollama pull <model>` |
| cannot reach host Ollama | every service is on the internal network | keep the bundled `ollama` service, or apply the non-isolated host-provider variant in §4.1 |
| web 502 | api not ready | `make logs`, wait for `readyz` |
| SELinux denies bind mount | missing label | append `:Z` to the volume |
| GPU not detected | toolkit missing | install nvidia-container-toolkit or run Ollama on host |
| slow first analysis | CPU inference + cold model | preload with `ollama run <model> ""`, keep-alive 10m |

---

## 9.1 Runtime matrix

The same `deploy/compose.yaml` is used for every runtime; only the CLI prefix
changes (`docker compose`, `kiri compose`, `podman compose`). This matrix records
what was executed for the 2.0.2 release and on which host. The sanctioned
Podman install on the release host failed on a stale package mirror (192
pending system updates, HTTP 404); no live build/up was recorded.

| Runtime | Install | Compose | Verified here |
|---|---|---|---|
| Docker Engine | distro package or rootless Docker | `docker compose` | detection + dry-run parity; live build/up **not** run (no runtime on the release host) |
| Podman | distro package + `podman-compose` | `podman compose` | detection (rootless/rootful stubs) + dry-run parity; sanctioned install failed on stale mirror, live build/up **not** run |
| Kiri (beta) | vendor 0.3.x package | `kiri compose` | **live build/up recorded** on Kiri 0.3.0 (R11): readyz 2.0.2/0002, web 200, internal network, egress blocked; Docker/Podman not live |

The parity test starts `up.sh --dry-run` under stub binaries for Docker,
Podman, and Kiri. Docker/Podman share one compose invocation; Kiri builds with
`kiri build` and starts Compose with `up -d --no-build` (Kiri 0.3.x's Compose
build cannot export images back to the daemon). The Kiri live run is recorded
in `docs/VERIFICATION.md` ("R11") and `docs/CONTAINERS.md`.

### Upgrades

1. `make container-backup` (database, blobs, config).
2. `git pull` and pin the new image tag or digest.
3. `make down`, `make build-containers`, `make up`.
4. The API entrypoint runs `alembic upgrade head` before serving; check
   `curl 127.0.0.1:8000/api/v1/readyz` for the migration revision.

GPU passthrough is covered in §4.2; backups in §7; troubleshooting in §9.

---

## 10. Tier comparison

| | Tier 1 (project-local) | Tier 2 (containers) |
|---|---|---|
| Setup | `./scripts/isolated/onboard.sh` | install runtime + `make up` |
| System changes | none | one runtime |
| Isolation | paths only | namespaces, cgroups, read-only rootfs |
| GPU | native | needs device reservation |
| Model cache | `.local/models` | bind mount `../data/ollama:/models` |
| Offline | process-level guard | network namespace + `internal: true` |
| Best for | single dev machine | shared host, stronger isolation, reproducible deploys |

---

## 11. Acceptance criteria

- [ ] `make up` succeeds on Docker, Kiri, and Podman with the same compose file.
- [ ] Only `127.0.0.1` ports are published; `internal` network has no egress.
- [ ] All containers run non-root with `no-new-privileges` and dropped caps.
- [ ] No Docker socket mount, no privileged mode, no host network by default.
- [ ] `readyz` is green after a cold start; provider-down still serves the UI.
- [ ] Data written by containers is owned correctly and survives `make down`.
- [ ] Backup/restore round-trips DB, blobs, and config.
- [ ] Kiri is selectable by environment variable and documented as beta.
- [ ] Tier 1 still works with no container runtime installed.
- [ ] Switching runtimes requires no application code change.

---

## 12. systemd user units (no container runtime)

Two optional templates live in `deploy/` and are never installed automatically:

- `clauseai.service` — FastAPI on `127.0.0.1:8000`, runs migrations first.
- `clauseai-worker.service` — the analysis worker sharing the same data.

They assume the repository is at `~/Projects/clause-ai`; change
`WorkingDirectory` and every `%h/Projects/clause-ai` path if yours differs.
Both units run as the user, set `UMask=0077`, `NoNewPrivileges`,
`ProtectSystem=strict`, `ProtectHome=read-only`, and write only to `data/`,
`backups/`, and `.local/`.

```bash
cp deploy/clauseai.service deploy/clauseai-worker.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now clauseai clauseai-worker
systemctl --user status clauseai
```

Verify the templates with:

```bash
systemd-analyze verify deploy/clauseai.service deploy/clauseai-worker.service
```

This is Tier 1 behaviour: no sudo, no system unit, no installer. The units are
for users who want the API to survive logout (`loginctl enable-linger <user>`)
without running containers.
