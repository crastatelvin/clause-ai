# Milestone 3 verification

Evidence that the risk engine v2, retrieval, and grounded chat work together on
this machine. Every number comes from a command recorded below; nothing here is
estimated.

## Gates

| gate | command | result |
| --- | --- | --- |
| lint | `.venv/bin/ruff check .` | all checks passed |
| types | `.venv/bin/mypy engine/clauseai` | no issues, 91 source files |
| tests | `.venv/bin/pytest tests -q` | 947 passed |
| verify | `./scripts/verify.sh --fast` | pass (web build skipped, `web/` not implemented) |
| risk F1 | `clause eval --dataset tests/eval` | 1.00 (baseline 0.70, see below) |

## Risk accuracy against the annotated dataset

| stage | precision | recall | F1 |
| --- | --- | --- | --- |
| baseline (M3-12, untouched pack) | 0.95 | 0.56 | 0.70 |
| after the M3-15 rule repair | 1.00 | 1.00 | 1.00 |

The post-repair number is in-sample: the fixes were written against the wording
that baseline run exposed. `docs/EVALUATION.md` states that plainly and explains
how to restore an honest estimate (add contracts, do not repair rules against
them).

## End-to-end run on the sample NDA

Local stack, real Ollama (`127.0.0.1:11435`), CPU inference, temporary database:

```bash
source scripts/isolated/env.sh
.venv/bin/python scripts/isolated/e2e_verify.py --json-out data/verification/e2e-m3.json
```

The run below used `qwen2.5:7b-instruct-q4_K_M` for analysis and chat, and
`nomic-embed-text` for chunk vectors. The harness uploads the sample NDA through
the API, lets the worker consume both jobs, then asks each finished report
*"How long must the recipient keep confidential information?"*.

| step | observation |
| --- | --- |
| rules-only analysis | 0.6 s, score 100/CRITICAL, findings `data_sharing`, `unlimited_liability`, `governing_law_unfavorable` |
| coverage (rules) | 7 of 7 sections, 1006 of 1006 characters, `truncated: false`, `strategy: rules_only` |
| provenance | `rules_version: core_v1+a3431409da69`, provider `rules`, `ai_status: disabled` |
| grounding index (rules) | 8 chunks, exact offsets |
| grounded chat (rules) | 7.3 s, answer cited `[c4]`, 1 source, offsets resolve to real document text |
| LLM analysis (7B) | 93.0 s, `ai_status: ok`, 133-character summary, provider `ollama` |
| coverage (LLM) | 7 of 7 sections, 992 of 1006 characters, `truncated: false`, `strategy: single_pass` |
| grounding index (LLM) | 8 chunks, exact offsets |
| grounded chat (LLM) | 7.4 s, answer cited `[c4]`, 1 source, offsets resolve |

Chat latency follows model warmth: the same question took 23 s and 53 s on cold
runs of the same build, so only the answer and its citations are assertions; the
seconds are observations.

Citations resolve: every source's `char_start`/`char_end` slice non-empty text
from the uploaded document, which is also enforced as a test
(`tests/test_indexing.py`, `tests/api/test_chat.py`). Across runs the model wrote
both `[c4]` and `[ck_0004]`; both are reported to the client as the report-level
clause id `c4`.

No truncation beyond coverage: both runs analysed every section, and the LLM run
dropped only 14 characters of whitespace normalisation, with
`coverage.truncated` false and `sections_analyzed == sections_total`.

## Retrieval and chat contract, as verified

* An analysis is indexed when its job finishes: chunks with exact document
  offsets, embeddings when the local embedder is available, an FTS index always.
  Indexing never fails an analysis - a broken embedder degrades to lexical
  search and the job result records the mode.
* Chat retrieves per question inside one analysis, fuses keyword and vector
  results with RRF, and answers from those passages only.
* A question with no matching passage is answered with
  "I could not find that in this document." without calling the model.
* An answer that cites none of the retrieved passages is rewritten to that same
  message, and the thread stores the rewritten text, not the ungrounded tokens
  the client already saw streaming.
* Citations are reported as report-level clause ids whether the model copied the
  clause id (`c4`) or the passage id it was shown (`ck_0004`).
* `sources` in the done event carry chunk id, clause id, section, page, offsets,
  and a bounded quote, which is what a UI needs to jump to the text.

## Known gaps at the end of M3

* Score calibration: two annotated contracts land at 100/CRITICAL where the
  reviewer expected a lower band. The findings are right; formula v2 saturates
  when a high finding meets a missing critical protection.
* Protection precision 0.52: the pack reports protections missing in document
  types that do not need them (NDAs, DPAs). Fixing this needs document-type
  awareness, not pattern work.
* Latency: the 7B analysis took 93.0-136.8 s across four runs on an otherwise
  idle CPU, and chat 7-53 s depending on model warmth. Provider failures degrade
  to a rules-only report instead of failing the analysis.

---

# M4 — Frontend product

Run on the same machine as M3, with the API and model stubbed for browser tests
and the real engine running for the backend gate.

## What was checked

| Check | Command | Result |
| --- | --- | --- |
| TypeScript strict | `web/node_modules/.bin/tsc --noEmit -p web/tsconfig.json` | clean |
| Production build | `npm --prefix web run build` | 384.6 kB JS (115.9 kB gzip), 49.8 kB CSS (9.4 kB gzip) |
| Unit and component tests | `npm --prefix web test` | 127 passed in 21 files |
| End-to-end smoke, auth, and responsive | `npm --prefix web run e2e` | 18 passed |
| Backend gate | `./scripts/verify.sh --full` | ruff, mypy, 947 tests, web build/test/e2e, offline scan |

The Playwright suite runs offline against the production build with `page.route`
stubs. It covers the full flow (onboarding skip, upload, report, grounded chat
stream, PDF download with a success toast), a mobile drawer pass at 390×844, and
layout checks at 360, 768, 1024, and 1440 px across five routes with no
horizontal overflow. Sign-in coverage spans the first-run admin bootstrap with
recovery-code acknowledgement, guards with a `next` return path, wrong-password
and lockout feedback, keyboard-only submit, and axe checks on login and
first-run.

`./scripts/verify.sh --full` runs the Playwright suite with `CI=1`, so the gate
never reuses a stale preview server. It previously stopped at the production
build, which is how a mobile drawer test that clicked the drawer's own centre
point (its full-viewport scrim is centred under the 240 px drawer) stayed red
while the gate reported a pass. The test now clicks the exposed scrim strip and
also asserts that Escape dismisses the drawer.

Accessibility: axe reports no critical or serious issues on the design-system
catalogue and the library in both light and dark themes, and the keyboard focus
ring and `prefers-reduced-motion` behaviour are asserted in the browser.

## Local-only guarantees

- No CDN, Google Fonts, analytics, or cloud SDK is referenced. Fonts are bundled
  from `@fontsource`, and the only remote strings in the bundle are React's
  documentation URL and the SVG namespace, neither of which is fetched.
- The app calls only same-origin `/api/v1` (proxied by Vite in development) and
  streams over server-sent events; there is no absolute API origin.
- The offline static scan continues to pass in `--full` mode.

## Contrast changes made in M4

The original palette shipped a very light `--ink-faint`. Measured contrast was
1.8:1 for 12 px hints, and the orange/amber/green badge text was 3.6-4.4:1. The
light theme now uses `#75675a` for faint text and darker badge inks
(`#b8460a`, `#8a5a06`, `#1b6b3d`); the dark theme uses `#9c8c78` for faint text
and ink-on-red for the danger button. Every audited pair now meets 4.5:1.

## Known gaps at the end of M4

- Model download/pull is not exposed by the API, so it stays in the onboarding
  contract rather than a settings control.
- The bundle is a single chunk; route-level code splitting is a later
  performance item.
- Settings and administration panels surface the API's `403` rather than hiding
  controls from non-admins; the sidebar still lists Settings for every role.

---

# M5 — CLI, MCP, and Agent Skill

Run on the same machine, rules-only so no model is needed. The measured numbers
below come from `./scripts/verify.sh --full` at M5-12.

| Check | Command | Result |
| --- | --- | --- |
| Backend gate | `./scripts/verify.sh --full` | ruff, mypy, 1015 tests in 8:07, web build, 18 e2e, offline scan |
| Web unit | included in the gate | 127 tests in 21 files |
| Playwright | included in the gate | 18 passed in 21.6 s |
| Offline scan | included in the gate | 26 URLs, all loopback or bootstrap-only |
| Surface parity | `scripts/isolated/verify_skill_surfaces.py` | CLI, MCP, and skill reports structurally identical |

## Same document, three surfaces

`scripts/isolated/verify_skill_surfaces.py` analyses
`skill/clause-ai/assets/sample-nda.txt` three ways: `clause analyze --json`, an
MCP `analyze` call through the SDK client, and
`skill/clause-ai/scripts/clause_cli.py --no-api`. All three returned the same
report contract (top level, document, risk score, risk, clause, provenance) and
the same result for this document: 100/CRITICAL, 3 findings, 6 missing
protections. Each report was validated with `clauseai.models.Report`, not just a
key comparison. Exit code 0, `mismatched: []`.

## MCP

The server was exercised over stdio (raw `initialize` / `tools/list` JSON-RPC)
and through the SDK memory client. `tools/list` returns the seven tools, the
resources list the two templates, and the prompts render. MCP Inspector speaks
the same stdio protocol; it was not available offline, so the protocol-level
handshake stands in for it and is recorded here rather than claimed as an
Inspector run.

## Skill

The skill wrapper was verified in both modes: with a real API and worker running
(`via: api`) and with the API unreachable (`via: engine`). A third case - API
reachable but no worker consuming the queue - falls back after eight seconds
instead of waiting for the job timeout. The folder's frontmatter parses, every
relative link exists, and the bundled sample runs through the engine.

## Known gaps at the end of M5

- The skill was not loaded into a third-party agent host during this run; the
  wrapper invocation and frontmatter validation are the reproducible proxy.
- `clause serve` is covered by a unit test that stubs uvicorn, not by binding a
  port in the gate.
- The MCP server and CLI are rules-only in the automated checks; model-backed
  runs are covered by the separate real-model smoke (`scripts/isolated/e2e_verify.py`).

## M5 review fixes, re-measured

Five defects found in review were fixed and re-verified before starting M6:

| Fix | Commit | Proof |
| --- | --- | --- |
| citations resolved on full-context chat (CLI, MCP, skill) | `7563a53` | patched reply "See [c4]." returns `["c4"]`; `[c99]` dropped |
| unmigrated MCP database is a typed error | `156ecf2` | `database_not_migrated`, names the alembic command, no SQL |
| stdin detects PDF/DOCX/UTF-8 | `6c3fe8d` | deflated and uncompressed PDFs, DOCX, UTF-8, binary rejection |
| universal schemas include all eight MCP tools | `b13ceb3` | set equality with live `list_tools` |
| honest envelopes and guards | `a4689f4` | `doctor_failed`, `missing_extra`, `--rules-only`+`--model`, symlink escape, wrapper prefix |

Full gate after the fixes: ruff + mypy clean, **1033 pytest** in 7:56, web build,
**127 vitest**, **18 Playwright** in 22.6 s, offline scan 26 URLs. `result: pass`.

## M6-07 checkpoint: full gate after the first hardening items

After M6-01 through M6-06 (auth tests, upload/parsing hardening,
prompt-injection defenses, PII redaction, encryption at rest, strict offline
check) the full gate ran again:

| Check | Result |
| --- | --- |
| ruff | clean |
| mypy | clean (96 modules) |
| pytest | **1079 passed** in 9:14 |
| web build | clean |
| vitest | **127 passed** (21 files) |
| Playwright | **18 passed** in 23.9 s |
| offline scan | 26 URLs, all loopback or bootstrap-only |
| `make offline-check` | pass (deliberate external call blocked) |
| `make audit` | pass; **0 runtime** advisories |

The dependency audit reports one known development-only advisory: pytest
8.4.2 (`PYSEC-2026-1845`, a `/tmp/pytest-of-{user}` local DoS fixed in 9.0.3).
The engine pins `pytest>=8.3,<9`; the advisory does not affect the runtime
surface. `npm audit` is skipped by policy: the web app keeps
`pnpm-lock.yaml` and no `package-lock.json`, which npm audit requires. Both
facts are recorded in `docs/THIRD_PARTY.md`, regenerated by `make audit`.

Golden report snapshots were regenerated once because `AnalysisOptions` gained
`redact_pii` (`null` when the install default applies).

## M6-13 clean-state release validation

Starting from `make clean-local` (removed run/log/cache state, kept `.venv`,
models, and the database), the documented flow ran end to end:

| Step | Result |
| --- | --- |
| `scripts/isolated/bootstrap_tools.sh` | pass; uv 0.13.12, Python 3.12.16, engine reinstalled |
| `onboard.sh --yes --json --skip-llm-smoke` | completed 8/8 steps; Ollama 0.40.19, `qwen2.5:7b-instruct-q4_K_M`; smoke 3 findings, score 100/CRITICAL |
| `clause analyze sample_docs/sample_nda.txt --output …` | pass in 4 m 16 s (7B, CPU) |
| `clause chat --report … "Which clauses should we negotiate first?"` | pass in 1 m 18 s; cited `[c5]`/`[c7]` |
| `clause export --format md/pdf/docx` | pass; 6.8 KB / 8.0 KB / 39 KB |
| `make offline-check` | pass with the socket blocker active; deliberate external call failed |
| `pytest -q` | **1097 passed** in 7:38 |

One defect surfaced and was fixed here: the static scan rejected the compose
service URL `http://ollama:11435` and nginx's `http://api:8000`. Both are
Docker-network names, not egress, so the scan now allows `api`, `web`, and
`ollama` hostnames with a port and skips tool caches (`.pytest_cache`,
`__pycache__`, `.mypy_cache`, `.ruff_cache`). Scan count moved from 26 to 36
URLs as the container files entered the tree.

The full gate (web build, vitest, Playwright) runs in M6-14.

## M6-14 release candidate: 2.0.0

`VERSION`, `engine/pyproject.toml`, `engine/clauseai/__init__.py`, and
`web/package.json` all report **2.0.0**. The running API confirms it:

```json
{"status":"ready","version":"2.0.0",
 "checks":{"database":{"ok":true},
           "migrations":{"ok":true,"detail":"0002"},
           "data_dirs":{"ok":true}}}
```

Report schema version is `2`, and Alembic has a single head at revision
`0002`. `CHANGELOG.md` records the release, its security work, and known
limitations. Golden report snapshots were regenerated for the final version
string.

### Tier 1 gate

| Check | Result |
| --- | --- |
| ruff | clean |
| mypy | clean (96 modules) |
| pytest | **1101 passed** in 8:54 |
| web build | clean |
| vitest | **127 passed** (21 files) |
| Playwright | **18 passed** in 22.9 s |
| offline scan | 36 URLs, all loopback, compose-internal, or bootstrap-only |
| `make verify-containers` | static contract pass |

One flaky test was fixed rather than muted: `doctor` trusted a live PID file
for any port, so a deliberately occupied random port was reported as healthy
while an unrelated API process was running. The pid branch now probes the
service over HTTP before claiming the port.

### Tier 2

This host has no Docker, Podman, or Kiri, so the compose build and `make up`
were not executed. `make verify-containers` validated the static contract:
read-only root filesystems, `cap_drop: ALL`, `no-new-privileges`, non-root
users, loopback-only published ports, and an internal backend network.
`docker compose config -q` and the image build remain unverified here; this is
the same gap recorded at M6-09 and is called out in `docs/CONTAINERS.md`.

## M6-21 final gate

The release candidate was re-checked after the container work:

| Check | Result |
| --- | --- |
| `./scripts/verify.sh --full` | **pass**; 1130 pytest in 8:27, 128 Vitest, 18 Playwright |
| `make offline-check` | pass; 37 URLs, deliberate external call blocked |
| `verify_isolation.sh` | pass |
| `readyz` | `2.0.0`, migrations `0002` |

Two defects surfaced in this gate and were fixed: runtime detection treated
the documented `CLAUSE_CONTAINER_RUNTIME=auto` default as an unknown runtime,
and `install_runtime.sh` consumed its own flag value twice. Both have tests.
Tier 2 remains statically validated only; no container runtime exists on this
host.

## R5: live Tier 2 attempt (left unexecuted)

R1–R4 fixed the container entrypoint, compose environment, build context, and
static contract, so the remaining unknown is a live runtime. On this host:

```bash
./scripts/container/install_runtime.sh --runtime podman --execute
# [info] podman is system software; podman.io/docs/installation
# [info] suggested: sudo pacman -S --needed --noconfirm podman podman-compose
# ...
# error: failed retrieving file 'python-protobuf-...' from mirror6.krfoss.org : HTTP 404
# error: failed retrieving file 'passt-...' from mirror6.krfoss.org : HTTP 404
# error: failed to commit transaction (failed to retrieve some files)
```

The sanctioned installer detected the host package manager (CachyOS/Arch,
`pacman`) and ran the install transaction. It failed because the local sync
database is stale: the host has **192 pending updates**, and the configured
mirror no longer serves the older package versions the database points at
(HTTP 404 for `python-protobuf` and `passt`). Completing the install would
require a full `pacman -Syu` system upgrade, which is outside the sanctioned
"install exactly one runtime" step and was not performed.

Because no runtime (Docker, Podman, or Kiri) is installed, `make build-containers`,
`make up`, the live branch of `scripts/container/verify.sh`, `make container-backup`,
and `make down` could not run. The checklist line R5 stays unchecked. The
reproducible evidence remains the static contract (`make verify-containers`, now
including entrypoint and compose-settings checks) and the dry-run/parity tests.

## R7: v2.0.1 final gate

| Check | Result |
| --- | --- |
| `./scripts/verify.sh --full` | **pass**; 1144 pytest in 9:54, 128 Vitest, 18 Playwright |
| `make offline-check` | pass; 37 URLs, deliberate external call blocked |
| `verify_isolation.sh` | pass |
| `verify_skill_surfaces.py` | pass; `mismatched: []` |
| `readyz` | `2.0.1`, migration `0002` |

v2.0.0 remains untouched; v2.0.1 carries the container fixes (R1–R4), the
documentation reconciliation (R6), and the honest record of the blocked live
Tier 2 run (R5).

## R10: v2.0.2 final gate

| Check | Result |
| --- | --- |
| `./scripts/verify.sh --full` | **pass**; 1147 pytest in 8:11, 128 Vitest, 18 Playwright |
| `make offline-check` | pass; 37 URLs, deliberate external call blocked |
| `verify_isolation.sh` | pass |
| `verify_skill_surfaces.py` | pass; `mismatched: []` |
| `readyz` | `2.0.2`, migration `0002` |

R8 moved `api` and `web` onto the internal `backend` network only (no `edge`);
R9 corrected the remaining deployment claims. R11 (live Tier 2) remains
unexecuted: no container runtime exists on this host and the sanctioned Podman
install still fails on a stale mirror.

## R11: live Tier 2 on Kiri 0.3.0

A real Kiri runtime was available on the host (engine 0.3.0, Docker API 1.47,
bundled Docker CLI 29.9.2, Compose v5.8.0). It was used directly; the
sanctioned install script was not needed because the engine was already
running.

Live run:

| Step | Result |
| --- | --- |
| `make build-containers` | pass; API/worker/web/ollama images built with `kiri build` (web pnpm build succeeded on Alpine) |
| `make up` | pass; four containers started, API and web healthy |
| `readyz` | `{"status":"ready","version":"2.0.2","checks":{"database":{"ok":true},"migrations":{"ok":true,"detail":"0002"},"data_dirs":{"ok":true}}}` |
| host -> `127.0.0.1:8000` / `:8080` | reachable; web returned HTTP 200 (R8 loopback-on-internal proof) |
| network | `clauseai_backend internal=true`; no other network |
| api uid | `1000` (host UID from compose `user:`; image default 10001), non-root |
| data path | container `/app/data` -> host `/home/devi/Projects/clause-ai/data` |
| worker egress `1.1.1.1:443` | `OSError: [Errno 101] Network is unreachable` |
| api egress `1.1.1.1:443` | `OSError: [Errno 101] Network is unreachable` |
| `scripts/container/verify.sh` | `[ok] compose config validated by kiri` (live branch) |
| `make container-backup` | archive `clauseai-20261218T121137Z.tar.gz`, schema `0002`, 5 entries |
| `make down` | containers and `clauseai_backend` removed |

Two defects were found and fixed during the live run:

1. The API/worker containers exited because `alembic` calls `paths.ensure()`,
   which creates `/app/.local/logs` on a read-only rootfs. The API image now
   creates `/app/.local/logs`, compose bind-mounts `../data/logs` there for
   `api` and `worker`, and `prepare_dirs` creates it.
2. Kiri 0.3.x `kiri compose build` fails exporting BuildKit images back to the
   daemon (`dial tcp 172.17.0.1:... i/o timeout`). `build.sh`/`up.sh` now use
   `kiri build` for Kiri and start Compose with `up -d --no-build`.

Docker and Podman live runs are still unrecorded; the matrix row stays
"partially verified".

## R12: v2.0.3 final gate

| Check | Result |
| --- | --- |
| `./scripts/verify.sh --full` | **pass**; 1149 pytest in 7:11, 128 Vitest, 18 Playwright |
| `make offline-check` | pass; 38 URLs, deliberate external call blocked |
| `verify_isolation.sh` | pass |
| `verify_skill_surfaces.py` | pass; `mismatched: []` |
| `readyz` | `2.0.3`, migration `0002` |

v2.0.3 carries the R11 live Kiri fixes (writable `/app/.local/logs` mount and
the Kiri build path). v2.0.0, v2.0.1, and v2.0.2 tags are unchanged.
