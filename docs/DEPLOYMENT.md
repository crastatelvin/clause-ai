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

Multi-stage, distroless-ish runtime:

```dockerfile
# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS build
WORKDIR /app
COPY engine/pyproject.toml engine/
COPY engine/ engine/
RUN pip install --no-cache-dir --prefix=/install "engine[api]"

FROM python:3.12-slim
RUN useradd -r -u 10001 -g nogroup clauseai
COPY --from=build /install /usr/local
COPY engine/ /app/engine/
COPY api/ /app/api/
COPY rules/ /app/rules/
COPY prompts/ /app/prompts/
WORKDIR /app
ENV PYTHONUNBUFFERED=1 CLAUSE_DATA_DIR=/data CLAUSE_CONFIG_DIR=/config
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/healthz')"
ENTRYPOINT ["python","-m","uvicorn","api.main:app","--host","0.0.0.0","--port","8000"]
```

### 3.2 `deploy/Dockerfile.web`

```dockerfile
FROM node:22-slim AS build
WORKDIR /app
COPY web/package.json web/pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

FROM nginx:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
```

The web image serves static files and proxies `/api` and `/ws` to `api:8000`, so
the browser sees one origin and no CORS is needed.

### 3.3 `deploy/Dockerfile.ollama`

Optional. Use the official `ollama/ollama` image and mount the model volume;
build a thin wrapper only to pin the digest:

```dockerfile
FROM ollama/ollama:0.5.4
ENV OLLAMA_HOST=0.0.0.0:11434 OLLAMA_MODELS=/models
VOLUME ["/models"]
```

---

## 4. Compose topology

`deploy/compose.yaml`:

```yaml
name: clauseai

x-hardening: &hardening
  security_opt: ["no-new-privileges:true"]
  cap_drop: ["ALL"]
  restart: unless-stopped
  logging:
    driver: json-file
    options: { max-size: "10m", max-file: "3" }

services:
  ollama:
    build: { context: ., dockerfile: deploy/Dockerfile.ollama }
    image: clauseai/ollama:${CLAUSE_VERSION:-dev}
    volumes:
      - models:/models
    networks: [internal]
    ports: ["127.0.0.1:11435:11434"]   # loopback only
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 30s
      timeout: 10s
      retries: 5
    <<: *hardening

  api:
    build: { context: ., dockerfile: deploy/Dockerfile.api }
    image: clauseai/api:${CLAUSE_VERSION:-dev}
    depends_on:
      ollama: { condition: service_healthy }
    environment:
      CLAUSE_OFFLINE: "1"
      CLAUSE_DATA_DIR: /data
      CLAUSE_CONFIG_DIR: /config
      CLAUSE_OLLAMA_URL: http://ollama:11434
      CLAUSE_API_HOST: 0.0.0.0
      CLAUSE_TRUST_PROXY: "1"
    volumes:
      - ./data:/data
      - ./config:/config:ro
    networks: [internal, edge]
    ports: ["127.0.0.1:8000:8000"]
    read_only: true
    tmpfs: ["/tmp"]
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/healthz')"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 20s
    <<: *hardening

  worker:
    image: clauseai/api:${CLAUSE_VERSION:-dev}
    command: ["python", "-m", "clauseai.worker"]
    depends_on:
      api: { condition: service_healthy }
    environment:
      CLAUSE_OFFLINE: "1"
      CLAUSE_DATA_DIR: /data
      CLAUSE_OLLAMA_URL: http://ollama:11434
    volumes:
      - ./data:/data
      - ./config:/config:ro
    networks: [internal]
    read_only: true
    tmpfs: ["/tmp"]
    <<: *hardening

  web:
    build: { context: ., dockerfile: deploy/Dockerfile.web }
    image: clauseai/web:${CLAUSE_VERSION:-dev}
    depends_on:
      api: { condition: service_healthy }
    networks: [edge]
    ports: ["127.0.0.1:8080:8080"]
    read_only: true
    tmpfs: ["/tmp", "/var/cache/nginx", "/var/run"]
    <<: *hardening

networks:
  internal: { internal: true }     # ollama/worker: no egress
  edge: {}                         # api/web: loopback-published only

volumes:
  models: {}
```

Notes:

- `internal: true` means the worker cannot reach the internet at all; only the
  web/api edge is published, and only on `127.0.0.1`.
- `./data` and `./config` are bind mounts so backups and inspection stay simple.
  On SELinux hosts add `:Z`.
- The model volume is a named volume by default. To reuse the Tier-1 model cache,
  bind-mount `./.local/models/ollama:/models` instead.
- No container runs as root; `read_only: true` except for declared tmpfs.
- No `privileged`, no host network, no Docker socket mount.

### 4.1 Host-provider variant

If Ollama runs on the host (Tier 1), remove the `ollama` service and set:

```yaml
    extra_hosts: ["host.docker.internal:host-gateway"]
    environment:
      CLAUSE_OLLAMA_URL: http://host.docker.internal:11435
```

On Linux `network_mode: host` also works but removes network isolation; prefer
`host-gateway`.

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

Every script takes `--dry-run` and prints the compose command it would run.
Without a runtime, the scripts exit 1 with an install hint instead of falling
back silently. On first launch the web UI asks for the admin account at
`/first-run`.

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
| web | `GET /healthz` | static server up |
| api | `GET /api/v1/healthz` | process up |
| api | `GET /api/v1/readyz` | DB migrated, data writable, provider reachable |
| ollama | `ollama list` | daemon up |

Startup order is enforced by `depends_on: condition: service_healthy`. The API
still starts if the provider is down (readiness reports `degraded`) so the UI can
show onboarding and rules-only analysis.

---

## 7. Data and backups

| Path | Contents | Backup |
|---|---|---|
| `./data/clauseai.db` | all metadata, users, analyses | yes |
| `./data/blobs/` | uploaded documents | yes |
| `./data/onboarding.json` | setup state | yes |
| `./config/` | models, rules, app config | yes |
| `models` volume | model weights | no (re-pull) |

`make backup` uses SQLite’s backup API (not a raw copy) so WAL is consistent,
then archives blobs and config. Restore stops services, verifies the archive
manifest and checksums, replaces, and runs migrations.

---

## 8. Isolation verification (Tier 2)

`scripts/container/verify.sh` asserts:

```bash
# no privileged containers, no docker socket, no host network
docker compose -f deploy/compose.yaml config \
  | grep -E 'privileged: true|/var/run/docker.sock|network_mode: host' && exit 1

# only loopback-published ports
docker compose -f deploy/compose.yaml ps --format json \
  | jq -e '.[] | select(.Publishers[]?.URL != "127.0.0.1") | empty'

# api is not root
[ "$(docker compose exec -T api id -u)" != "0" ]

# data dir stays inside the project
docker compose exec -T api python -c "import os;print(os.path.realpath('/data'))"

# worker has no egress
docker compose exec -T worker python - <<'PY'
import socket
try:
    socket.create_connection(("1.1.1.1", 443), timeout=2)
    raise SystemExit("worker reached the internet")
except OSError:
    pass
PY
```

---

## 9. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `docker: command not found` | runtime not installed | run `install_runtime.sh` |
| `permission denied /var/run/docker.sock` | user not in `docker` group | use rootless Docker or `sudo usermod -aG docker $USER` (one-time) |
| Kiri context not used | another context active | `docker context use kiri` or `CLAUSE_CONTAINER_RUNTIME=kiri` |
| Kiri daemon stopped | service inactive | `sudo systemctl start kiri` (installed by Kiri) |
| `api` unhealthy | DB permission on bind mount | `chown -R 10001:65534 data` |
| `ollama` unhealthy | model volume empty | `docker compose exec ollama ollama pull <model>` |
| cannot reach host Ollama | bridge networking | add `host.docker.internal:host-gateway` |
| web 502 | api not ready | `make logs`, wait for `readyz` |
| SELinux denies bind mount | missing label | append `:Z` to the volume |
| GPU not detected | toolkit missing | install nvidia-container-toolkit or run Ollama on host |
| slow first analysis | CPU inference + cold model | preload with `ollama run <model> ""`, keep-alive 10m |

---

## 9.1 Runtime matrix

The same `deploy/compose.yaml` is used for every runtime; only the CLI prefix
changes (`docker compose`, `kiri compose`, `podman compose`). This matrix records
what was executed for release 2.0.0 and on which host.

| Runtime | Install | Compose | Verified here |
|---|---|---|---|
| Docker Engine | distro package or rootless Docker | `docker compose` | detection + dry-run parity; live build/up **not** run (no Docker on the release host) |
| Podman | distro package + `podman-compose` | `podman compose` | detection (rootless/rootful stubs) + dry-run parity; live build/up **not** run |
| Kiri (beta) | vendor 0.3.x package | `kiri compose` | detection + dry-run parity; live build/up **not** run |

The parity test starts `up.sh --dry-run` under stub binaries for all three and
asserts identical compose arguments apart from the binary path. A real matrix
run requires installing a runtime; record the output here when one is available.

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
| Model cache | `.local/models` | named volume or bind mount |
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
