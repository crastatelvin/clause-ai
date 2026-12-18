# Isolated Setup — No System-Wide Installs

> This document defines how ClauseAI is built, run, and tested **entirely inside
> the project directory**. It is a hard requirement, not a preference.

---

## 1. Rules

These rules govern the **host toolchain** (Tier 1). The one sanctioned exception
is installing a container runtime for Tier 2, described in §12.

1. **No `sudo` for the app.** Every app script aborts if run as root. Runtime
   installation is the only step that may use `sudo`, and only in
   `scripts/container/install_runtime.sh`.
2. **No system package manager** for Python/Node/system libraries. No `apt`,
   `pacman`, `dnf`, `brew` — except the single container-runtime package in
   Tier 2.
3. **No global language installs.** No `pip install` outside `.venv`, no
   `npm install -g`, no `pnpm add -g`, no `cargo install` into `~/.cargo`.
4. **No ClauseAI systemd units.** Use project scripts to start/stop services.
   A unit file may be *provided* in `deploy/` for operators who want it, but the
   bootstrap never installs it. A container runtime may install its own daemon
   service; that is the runtime's business, not ours.
5. **No writes outside the project tree** except reading system libraries and
   the container runtime's own store (`/var/lib/docker`, `/var/lib/kiri`, or the
   rootless equivalent). Runtime data, models, caches, logs, PIDs, and sockets
   all live under the repository root or named volumes.
6. **No Docker requirement.** Container deployment is optional; Tier 1 must
   always work with no runtime installed.
7. **Local and offline by default.** Network is needed only during bootstrap
   to download portable tools and model weights; afterwards the app runs
   offline. Operators may explicitly enable a BYOK online provider from
   Settings → Providers (see `docs/PROVIDERS.md`), which requires consent and
   switches the persisted offline override off.

---

## 2. Directory layout

All generated content is gitignored.

```
clause-ai/
├── .local/                      # project-local toolchain + model cache
│   ├── bin/                     # uv, helper binaries
│   ├── python/                  # python-build-standalone (3.12)
│   ├── cache/                   # uv, pnpm, npm caches
│   ├── downloads/               # verified archives (can be deleted)
│   ├── home/                    # isolated HOME for provider processes
│   ├── ollama/                  # portable Ollama tree (bin/ + lib/)
│   ├── llama.cpp/              # portable llama.cpp tree
│   ├── models/
│   │   ├── ollama/              # OLLAMA_MODELS
│   │   └── gguf/                # llama.cpp GGUFs
│   ├── logs/
│   └── run/                     # pid files
├── .venv/                       # Python virtual environment
├── data/                        # application data (DB, blobs, exports, backups)
│   ├── clauseai.db
│   ├── blobs/
│   ├── exports/
│   ├── backups/
│   └── onboarding.json
├── web/node_modules/            # frontend dependencies
├── engine/                      # Python package
├── api/                         # FastAPI app
├── web/                         # Vite frontend
├── scripts/isolated/            # bootstrap, env, start, stop, doctor, verify
├── config/                      # committed defaults; *.local.yaml gitignored
├── .env.local                   # generated, gitignored
├── Makefile
└── ...
```

### Disk expectations

| Item | Approx size |
|---|---|
| Python 3.12 + venv | 0.4–0.8 GB |
| `web/node_modules` | 0.3–0.6 GB |
| Ollama portable + 7B Q4 + embeddings | 5–7 GB |
| 14B Q4 (optional) | +8–9 GB |
| Application data | grows with documents |

Plan for **10–20 GB free** for the default profile.

---

## 3. Environment contract

A generated `.env.local` (gitignored) and `scripts/isolated/env.sh` define every
path. Nothing relies on shell profile changes.

```bash
# scripts/isolated/env.sh (generated, sourced by all scripts)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export CLAUSE_HOME="$ROOT"
export CLAUSE_LOCAL="$ROOT/.local"
export CLAUSE_DATA_DIR="$ROOT/data"
export CLAUSE_CONFIG_DIR="$ROOT/config"
export CLAUSE_OFFLINE=1

export PATH="$CLAUSE_LOCAL/bin:$ROOT/.venv/bin:$PATH"
export UV_PYTHON_INSTALL_DIR="$CLAUSE_LOCAL/python"
export UV_CACHE_DIR="$CLAUSE_LOCAL/cache/uv"

export OLLAMA_HOST="127.0.0.1:11435"          # avoid default 11434 clashes
export OLLAMA_MODELS="$CLAUSE_LOCAL/models/ollama"

export CLAUSE_API_HOST="127.0.0.1"
export CLAUSE_API_PORT="8000"
export CLAUSE_WEB_PORT="5173"
export CLAUSE_OLLAMA_URL="http://127.0.0.1:11435"
export CLAUSE_LLAMACPP_URL="http://127.0.0.1:8080/v1"

export PNPM_HOME="$CLAUSE_LOCAL/pnpm"
export PNPM_STORE_DIR="$CLAUSE_LOCAL/cache/pnpm-store"
export npm_config_cache="$CLAUSE_LOCAL/cache/npm"
```

`scripts/isolated/env.sh` also asserts:

- `$CLAUSE_HOME` is a directory and is the repo root.
- `$CLAUSE_LOCAL` and `$CLAUSE_DATA_DIR` are inside `$CLAUSE_HOME`.
- No path escapes the project root.

---

## 4. Portable toolchain

### 4.1 `uv` (project-local binary)

`scripts/isolated/bootstrap_tools.sh`:

1. Detect `uname -s`/`uname -m` (`x86_64`, `aarch64`).
2. Read pinned version + SHA256 from `tools/versions.env`.
3. Download the standalone `uv` tarball into `.local/downloads/`.
4. Verify checksum.
5. Extract `uv` to `.local/bin/uv`.
6. Export `UV_PYTHON_INSTALL_DIR` and `UV_CACHE_DIR` to project paths.
7. `uv python install 3.12` → `.local/python/`.
8. `uv venv .venv --python 3.12`.
9. `uv pip install --python .venv/bin/python -e "engine[api,mcp,dev]"`.

No `pip`, no global site-packages, no `~/.cache/uv`.

### 4.2 Node / pnpm

- Use the existing user-local Node (Node 26 is fine with Vite).
- Do **not** install Node globally.
- Use the existing `pnpm` if present; otherwise `npm` with a project-local cache.
- Always run `pnpm install --store-dir .local/cache/pnpm-store` from `web/`.
- `node_modules` stays inside `web/`.

If a future environment needs a different Node, install a portable Node tarball
into `.local/node/` and prepend it to `PATH`; **never** modify the system Node.

### 4.3 Python

- Prefer `uv`-managed CPython 3.12 inside `.local/python/`.
- If the download fails, fall back to the system `python3` **only if** it is
  ≥3.11, and print a warning. Python 3.14 may lack wheels for some deps; the
  pinned 3.12 path is the supported one.
- All dependencies live in `.venv/`.

---

## 5. Local model runtimes

### 5.1 Option A — Ollama portable (default)

Ollama is not installed system-wide. The release tarball is extracted into
`.local/ollama/` and run with an isolated `HOME` and model directory.

```bash
# download + verify (bootstrap)
mkdir -p .local/downloads .local/ollama .local/home .local/models/ollama
curl -fL "https://github.com/ollama/ollama/releases/download/v${OLLAMA_VERSION}/ollama-linux-${ARCH}.tgz" \
  -o .local/downloads/ollama.tgz
sha256sum -c tools/checksums/ollama-${ARCH}.sha256
tar -xzf .local/downloads/ollama.tgz -C .local/ollama

# run (scripts/isolated/start_ollama.sh)
HOME="$CLAUSE_LOCAL/home" \
OLLAMA_HOST="127.0.0.1:11435" \
OLLAMA_MODELS="$CLAUSE_LOCAL/models/ollama" \
"$CLAUSE_LOCAL/ollama/bin/ollama" serve
```

- Models land in `.local/models/ollama/`.
- The API listens only on loopback.
- No system service is created.
- `scripts/isolated/stop.sh` kills the PID from `.local/run/ollama.pid`.

### 5.2 Option B — llama.cpp portable

For a fully self-contained binary path with no home-directory side effects:

```bash
# prebuilt release archive (name varies by build)
curl -fL "https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_VERSION}/${LLAMA_ASSET}" \
  -o .local/downloads/llama.cpp.zip
unzip -q .local/downloads/llama.cpp.zip -d .local/llama.cpp

# run (scripts/isolated/start_llamacpp.sh)
"$CLAUSE_LOCAL/llama.cpp/llama-server" \
  -m "$CLAUSE_LOCAL/models/gguf/qwen2.5-7b-instruct-q4_k_m.gguf" \
  --host 127.0.0.1 --port 8080 -c 16384 -np 1
```

GGUF files are pinned by URL + SHA256 in `models/manifest.yaml`. No system
libraries are installed; the prebuilt binary uses the system glibc/libgomp that
already exist. If the binary does not run on this distro, fall back to Ollama or
build llama.cpp into `.local/llama.cpp` with `cmake` (compiler only, no install).

### 5.3 Option C — Existing local server

The user may already run LM Studio, Jan, vLLM, LocalAI, or another
OpenAI-compatible server. ClauseAI only needs:

```yaml
providers:
  external:
    type: openai_compat
    base_url: http://127.0.0.1:1234/v1
```

No install is performed. The onboarding wizard tests `/v1/models`.

### 5.4 Option D — Rules-only

No model required. The app runs the deterministic regex/taxonomy engine and
returns a complete report with `ai_status: disabled`. This is the fastest path
and a guaranteed fallback if model setup fails.

---

## 6. Bootstrap sequence

`./scripts/isolated/bootstrap.sh` performs, idempotently:

| Step | Action | Skipped when |
|---|---|---|
| 1 | Guard: not root, inside repo | – |
| 2 | Create `.local/`, `data/`, `config/`; chmod `0700` | exists |
| 3 | Write `.env.local` + `env.sh` | exists unless `--force` |
| 4 | Install portable `uv` | `.local/bin/uv` matches pinned version |
| 5 | Install Python 3.12 | `.local/python/3.12*` exists |
| 6 | Create `.venv`, install engine | `.venv` exists and `--skip-deps` not set |
| 7 | Install web deps | `web/node_modules` exists and `--skip-web` not set |
| 8 | Install chosen runtime | runtime binary exists |
| 9 | Pull chosen models | model already installed |
| 10 | Write `config/local.yaml` | `--force` |
| 11 | Run doctor + smoke test | `--skip-smoke` |
| 12 | Print start instructions | – |

Every step prints `[n/12]` and is safe to re-run. A lock file
`.local/run/bootstrap.lock` prevents concurrent runs.

### Commands

```bash
# interactive onboarding (recommended)
./scripts/isolated/onboard.sh

# non-interactive, default CPU profile
./scripts/isolated/bootstrap.sh --yes --profile cpu-balanced --runtime ollama

# verify isolation and health
./scripts/isolated/doctor.sh
./scripts/isolated/verify_isolation.sh

# start / stop
./scripts/isolated/start.sh          # provider + API + web
./scripts/isolated/stop.sh
```

---

## 7. Isolation verification

`scripts/isolated/verify_isolation.sh` fails loudly if any of these are false:

```bash
# interpreters and tools resolve inside the project
[ "$(command -v python)" = "$CLAUSE_HOME/.venv/bin/python" ]
[ "$(command -v uv)"     = "$CLAUSE_HOME/.local/bin/uv" ]

# model and data paths are inside the project
case "$OLLAMA_MODELS"    in "$CLAUSE_HOME"/*) ;; *) exit 1;; esac
case "$CLAUSE_DATA_DIR"  in "$CLAUSE_HOME"/*) ;; *) exit 1;; esac

# provider URLs are loopback
python - <<'PY'
import os, urllib.parse
for key in ("CLAUSE_OLLAMA_URL", "CLAUSE_LLAMACPP_URL"):
    url = os.environ.get(key, "")
    if url:
        host = urllib.parse.urlparse(url).hostname
        assert host in {"127.0.0.1", "::1", "localhost"}, (key, host)
PY

# no global installs recorded by our scripts
! grep -RInE 'sudo |pip install (?!-e)|npm install -g|pnpm add -g' scripts/ 2>/dev/null
```

`scripts/isolated/doctor.sh` additionally checks:

- Python version and importability of core deps.
- SQLite version and FTS5 availability.
- Writable data dir and free disk.
- Ports free / owned by our processes.
- Provider `/api/tags` or `/v1/models`.
- Embedding model present.
- Database integrity (`PRAGMA integrity_check`).
- No external hosts in generated config.

---

## 8. Offline verification

Three layers, from cheapest to strictest:

1. **Static scan** — fail on non-allowlisted external URLs in app source and
   built frontend assets. Allow only documentation links and model-download
   manifests used by bootstrap.
2. **Provider allowlist** — `security/egress.py` rejects any provider base URL
   whose host is not loopback when `CLAUSE_OFFLINE=1`.
3. **Dynamic run** — start API + `MockProvider` in a network namespace
   (`unshare -Urn`) when available; bring up loopback; run analyze, chat, and
   export. If `unshare` is unavailable, run with a stub HTTP transport that
   raises on any non-loopback connection and a proxy pointed at a dead port.

The strict test is optional in CI (kernel-dependent) but required before a
release on this machine.

---

## 9. Cleanup / uninstall

Everything is inside the project:

```bash
make clean-local     # removes .local, .venv, data, web/node_modules, backups
```

This deletes models and local data. The script requires typing `DELETE` unless
`--yes` is passed. No system files are touched.

---

## 10. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `uv: cannot execute` | wrong arch / corrupted download | delete `.local/bin/uv`, re-run bootstrap |
| Python 3.12 download fails | no network or proxy | retry; fallback to system Python ≥3.11 |
| Ollama exits immediately | missing `lib/ollama` or bad `HOME` | re-extract tarball; check `.local/ollama/lib` |
| `ollama: command not found` | not using `env.sh` | `source scripts/isolated/env.sh` |
| Port 11435 in use | another local service | change `OLLAMA_HOST`/`CLAUSE_OLLAMA_URL` |
| Model pull fails | network/disk | check free space; pull manually into `.local/models` |
| llama.cpp binary won't start | glibc/libgomp mismatch | use Ollama, or build into `.local/llama.cpp` |
| Node build fails | Node/CRA incompatibility | Vite is required; do not use `react-scripts` |
| SQLite lacks FTS5 | unusual build | use the bundled Python; verify `pragma compile_options` |
| `verify_isolation` fails on `python` | shell not sourced | `source scripts/isolated/env.sh` |

---

## 11. What "isolated" does *not* mean

Tier 1 (this document) isolates **installation and data paths**, not kernel
capabilities:

- It does not prevent the app from reading a file the user explicitly points it
  to.
- It does not make model downloads offline; bootstrap needs network once.
- It does not replace OS-level disk encryption. Optional app-level encryption
  (`storage.encrypt_at_rest`, AES-256-GCM, key at `data/keys/blobs.key` mode
  `0600` or `CLAUSE_BLOB_KEY`) covers document blobs only; run
  `clause encrypt-blobs` once to migrate existing blobs.

Tier 2 (§12) adds OS-level isolation: namespaces, cgroups, a read-only root
filesystem, a non-root user, dropped capabilities, no-new-privileges, and an
internal network with no egress. It is still not a VM: containers share the host
kernel. For kernel-level isolation use a VM or Kiri's `kiri machine` feature.

---

## 12. OS-level containers (Docker / Kiri / Podman)

This is the **only** sanctioned system-wide install. It is opt-in, and Tier 1
keeps working without it.

### 12.1 When to use it

- You want OS-level isolation between the app and the host.
- Multiple people or services share the machine.
- You want a reproducible deployment you can tear down cleanly.
- You want a network namespace that cannot reach the internet.

### 12.2 Runtime matrix

| Runtime | Install | Linux model | Notes |
|---|---|---|---|
| Docker Engine | `install_runtime.sh --runtime docker` | daemon on host kernel | reference, rootful or rootless |
| **Kiri** | `install_runtime.sh --runtime kiri` | daemon on host kernel, no VM | Rust, Apache-2.0, Docker-CLI/Compose/Engine-API compatible, beta |
| Podman | `install_runtime.sh --runtime podman` | daemonless, rootless | Compose via `podman compose` |

Kiri is a drop-in Docker alternative: it ships its own `docker`, Compose, and
buildx, and answers the Docker Engine API, so `deploy/compose.yaml` and the
Dockerfiles are unchanged. On Linux it runs on the host kernel with no VM. It is
in beta (0.3.x), so pin the version and keep another runtime available.

**Kiri warning:** `kiri share` publishes a container to the internet via
`runkiri.cloud`. ClauseAI never calls it and `verify_isolation.sh` fails if the
string appears in our scripts.

See [`DEPLOYMENT.md`](./DEPLOYMENT.md) for images, the compose topology, Kiri
install commands, GPU notes, backup, and troubleshooting.

### 12.3 Topology

```
host 127.0.0.1:8080 ──► web (nginx, read-only)
host 127.0.0.1:8000 ──► api (FastAPI, non-root)
                          │
                  internal network (no egress)
                    ├── worker
                    └── ollama
host 127.0.0.1:11435 ──► ollama (optional direct access)
```

- Only loopback ports are published.
- `internal: true` blocks egress for worker and ollama.
- Volumes: `./data`, `./config:ro`, models (named volume or
  `./.local/models/ollama`).
- All services: non-root, `cap_drop: [ALL]`, `no-new-privileges`,
  `read_only` rootfs with explicit tmpfs.

### 12.4 Commands

```bash
./scripts/container/install_runtime.sh --runtime kiri   # one-time, may sudo
export CLAUSE_CONTAINER_RUNTIME=kiri
./scripts/container/build.sh
make up          # start + wait for healthy
make ps
make logs
make container-doctor
make down
make backup
```

`make up` auto-detects Docker → Kiri → Podman unless
`CLAUSE_CONTAINER_RUNTIME` is set.

### 12.5 Verification

`scripts/container/verify.sh` checks: no privileged containers, no Docker socket
mount, no host networking, only loopback-published ports, non-root UID, data dir
inside the project, and no egress from the worker. `make isolation` runs it.

`make offline-check` is stricter about egress: it scans runtime code for
non-loopback URLs, requires a deliberate external connection to fail under a
socket blocker, then runs the rules engine and a focused unit subset with that
blocker active. When the kernel permits it, the run is repeated inside
`unshare -n`; this host refuses that, so the script reports the skip and the
Python-level blocker still covers the process.

`make audit` runs `pip-audit` against the frozen engine environment, regenerates
`docs/THIRD_PARTY.md`, and attempts `npm audit` for the web app. The web app
keeps `pnpm-lock.yaml` only, so npm audit is reported as skipped by policy;
Python runtime vulnerabilities fail the command, development-only advisories
warn.

### 12.6 Host Ollama with containers

On Linux, a bridged container cannot reach `127.0.0.1`. Use
`extra_hosts: ["host.docker.internal:host-gateway"]` and
`CLAUSE_OLLAMA_URL=http://host.docker.internal:11435`, or run the `ollama`
service inside compose. `network_mode: host` also works but discards network
isolation and is not the default.

### 12.7 Cleanup

```bash
make down                 # stop, keep data/models
make clean-containers     # remove images + named volumes (asks first)
```

Tier 1 cleanup remains `make clean-local`; the two are independent.
