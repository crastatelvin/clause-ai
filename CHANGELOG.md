# Changelog

All notable changes to ClauseAI. The format follows Keep a Changelog and the
project uses semantic versioning.

## [Unreleased]

### Added

- **BYOK online providers**: Settings → Providers (and `/api/v1/providers`) now
  supports local runtimes, native Anthropic and Gemini adapters, and
  OpenAI-compatible presets for OpenAI, Azure OpenAI, OpenRouter, Groq, Mistral,
  DeepSeek, xAI, Together, Fireworks, Perplexity, Cohere, Cerebras, Moonshot,
  Qwen, Zhipu, MiniMax, Nebius, SambaNova, plus a custom endpoint. Online
  providers require explicit consent, switch the persisted offline override when
  approved, and store API keys encrypted at rest; keys are never returned by the
  API. Provider routing and connection tests take effect without a restart.
- **Collapsible sidebar**: the desktop Chambers rail collapses to a narrow icon
  rail with accessible labels/tooltips, a smooth width transition, mobile
  drawer compatibility, and a persisted local-storage preference.
- **Sign out controls**: the sidebar footer shows the signed-in account and a
  Sign out button (also available as an icon in the collapsed rail), and the
  command palette exposes Sign out when an account session is active.

## [2.0.3] - 2026-12-18

Follow-up to the first live Tier 2 run on Kiri 0.3.0. v2.0.2's container stack
could start only after two runtime fixes; both are included here. Tier 1
behaviour is unchanged.

### Fixed

- **Container log directory on a read-only rootfs**: Alembic calls
  `paths.ensure()`, which creates `.local/logs`; the API image now creates
  `/app/.local/logs` and compose bind-mounts `../data/logs` there for `api` and
  `worker` (and `prepare_dirs` creates it).
- **Kiri container builds**: Kiri 0.3.x Compose build cannot export BuildKit
  images back to its daemon; `build.sh` and `up.sh` now use `kiri build` and
  start Compose with `up -d --no-build` when the runtime is Kiri. Docker and
  Podman keep the Compose build path.
- **Live evidence**: documented the Kiri 0.3.0 run in `docs/VERIFICATION.md`
  and `docs/CONTAINERS.md` (readyz 2.0.2/0002, loopback ports reachable from
  the host on the internal network, API/worker egress `ENETUNREACH`, non-root
  uid, live `verify.sh`, backup, and down).

### Known limitations

- Docker and Podman live runs are still unrecorded; both are verified through
  the static contract, dry-run tests, and runtime-parity stubs.

## [2.0.2] - 2026-12-18

Tier 1 behaviour is unchanged. This release closes the API egress/offline
contradiction in the container topology and corrects the remaining deployment
documentation.

### Fixed

- **Internal-only container networking**: dropped the `edge` bridge. `api`,
  `web`, `worker`, and `ollama` now all attach only to `backend`
  (`internal: true`) while `api` and `web` keep their `127.0.0.1` published
  ports. `CLAUSE_OFFLINE: "0"` is allowed only on services whose networks are
  all internal.
- **Static contract**: `scripts/container/validate.py` requires every service
  to have at least one network and every attached network to have
  `internal: true`; mutation tests fail when an `edge` network is added.
- **Installer**: `install_runtime.sh` no longer executes a literal placeholder
  Kiri package path. It prints the vendor download instruction for the detected
  package manager, exits 0 on `--execute` without `--package`, and installs a
  downloaded package only with an existing `--package PATH`.
- **Deployment docs**: corrected `CLAUSE_CONFIG_DIR` (read), `healthz` and
  `readyz` payloads, rule-pack location, bind-mounted model directory,
  container UID/GID, host-provider variant limitations, and the runtime matrix
  wording.

### Known limitations

- No live container run is recorded: the release host still has no runtime and
  the sanctioned Podman install failed on a stale package mirror. Static
  contract, dry-run, and runtime-parity tests cover what can run here.

## [2.0.1] - 2026-12-16

v2.0.0 shipped with a non-functional container path: the API entrypoint pointed
uvicorn at a module-level `app` that does not exist, and the compose
environment could not load settings because offline mode rejected the internal
service hostname `ollama`. This release fixes Tier 2 and records the deployment
state honestly; Tier 1 behaviour is unchanged.

### Fixed

- **Container API entrypoint**: starts `uvicorn --factory
  clauseai.api.main:create_app` and no longer trusts forwarded headers from any
  peer; the app honors them only when `access.trust_proxy` is enabled.
- **Compose environment**: `CLAUSE_OFFLINE=0` is set only on `api` and
  `worker`, whose egress is structurally blocked by the internal `backend`
  network. Tests now load settings with the exact compose environment and fail
  if the network or the override drifts.
- **Build context**: a root `.dockerignore` excludes `.venv`, `web/node_modules`,
  `.git`, caches, data, backups, and models; the web image copies only build
  inputs instead of overwriting Alpine packages with the host's
  `node_modules`.
- **Static contract**: `scripts/container/validate.py` now verifies the
  entrypoint target and that settings load under each engine service's compose
  environment, in addition to the existing hardening checks.
- **Installer**: `install_runtime.sh` detects `apt-get`, `dnf`, or `pacman`
  and runs the package manager with sudo only with `--execute`.
- **Docs**: deployment images, compose topology, verification, and commands
  now match the shipped files; README's offline onboarding command and the
  `dry-run` wording were corrected.

### Known limitations

- No live container run was possible on the release host: the sanctioned
  Podman install failed on a stale package mirror (192 pending system updates;
  HTTP 404s), and a full system upgrade was out of scope. `make up` remains
  verified by the static contract, dry-run tests, and runtime-parity stubs.

## [2.0.0] - 2026-12-15

The first release where the whole product runs on local models, from one
project folder, with no cloud dependency.

### Added

- **Analysis engine**: PDF/DOCX/TXT/MD parsing with page, size, archive, and
  timeout guards; clause and section extraction with source offsets; versioned
  jurisdiction rule packs; weighted 0–100 scoring; missing-protection detection;
  single-pass and map-reduce LLM analysis; grounded chat with hybrid retrieval
  (FTS5 + embeddings) and citations; report comparison.
- **Web app**: React/Vite interface with upload, analysis dashboard, findings,
  document viewer, chat, comparison heatmap, exports, library, settings,
  onboarding, and full account management. Self-hosted fonts and a cream/
  espresso design system with light and dark themes.
- **API**: FastAPI under `/api/v1` with documents, analyses, jobs, streaming
  chat over SSE, settings, rules, audit, users, data, and readiness probes.
- **Accounts**: Argon2 passwords, username or email sign-in, sessions with idle
  and absolute expiry, CSRF double-submit protection, scoped API tokens,
  invites, recovery codes, lockout throttling, and first-run admin bootstrap.
- **CLI**: `analyze`, `extract`, `chat`, `compare`, `export`, `eval`, `models`,
  `doctor`, `status`, `serve`, `encrypt-blobs`, and `version`, all with a
  `{ok,data}` JSON envelope and stable exit codes.
- **Automation surfaces**: MCP server (eight tools, resources, prompts), a
  portable agent skill with an API-first wrapper, and OpenAI/Anthropic/LangChain
  schemas plus a prompt pack.
- **Security**: optional PII redaction before model calls, optional AES-256-GCM
  encryption at rest for blobs, prompt-injection detection, upload content
  sniffing, and strict path confinement for MCP file access.
- **Isolation and operations**: project-local toolchain, resumable onboarding,
  corrected doctor diagnostics, hardened Docker/Podman/Kiri compose topology,
  optional systemd user units, static offline scanning, blocked-egress runs,
  dependency/licence audit, and a latency/memory benchmark.

### Changed

- Models are local only. Runtime providers are Ollama, llama.cpp, or the
  in-process mock; there is no cloud provider path.
- Runtime settings live in the local SQLite database; configuration files stay
  in `config/`.
- `make onboard` is resumable, supports `--json` and `--offline`, and never
  requires sudo or system-wide packages.

### Security

- Uploads are classified by content, not extension; arbitrary ZIPs, mismatched
  suffixes, encrypted PDFs, archive traversal, and compression bombs are
  rejected.
- Full-context chat resolves citations and never reports a fabricated clause id.
- Sessions, recovery codes, and API tokens are stored hashed; tokens are shown
  once.
- MCP file reads and writes are confined to the project root; an unmigrated
  database produces a typed error instead of a SQL stack trace.

### Known limitations

- Model pull is available from onboarding and the CLI, not from the settings
  API.
- The web bundle is a single chunk; no route-level code splitting yet.
- Container images are validated statically on hosts without Docker/Podman;
  the compose build and `readyz` check were not executed on such a host.
- The agent skill has not been loaded into a third-party agent host; the wrapper
  and frontmatter are validated, not a specific host integration.

[2.0.0]: https://github.com/crastatelvin/clause-ai/releases/tag/v2.0.0

## Release validation

- Tier 1 final gate: **1130 pytest**, 128 Vitest, 18 Playwright, ruff and mypy
  clean, offline scan 37 URLs, `make offline-check` and
  `verify_isolation.sh` green, `readyz` reports 2.0.0 with migration `0002`.
- Tier 2: compose and Dockerfile contract verified statically; live Docker,
  Kiri, and Podman runs are not recorded because none is installed on the
  release host.

v2.0.1 re-check: 1144 pytest, 128 Vitest, 18 Playwright, offline scan 37 URLs,
`make offline-check`, `verify_isolation.sh`, and `verify_skill_surfaces.py`
passed; `readyz` reports 2.0.1 with migration `0002`. Tier 2 live runs remain
unrecorded (see "Known limitations" under 2.0.1).

v2.0.2 re-check: 1147 pytest, 128 Vitest, 18 Playwright, offline scan 37 URLs,
the same isolation/offline/skill checks passed, and `readyz` reports 2.0.2 with
migration `0002`. Tier 2 live runs remain unrecorded (R11).

v2.0.3 re-check: 1149 pytest, 128 Vitest, 18 Playwright, offline scan 38 URLs,
the same isolation/offline/skill checks passed, and `readyz` reports 2.0.3 with
migration `0002`. The live Kiri 0.3.0 Tier 2 run is recorded under R11.
