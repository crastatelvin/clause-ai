# Architecture decisions — ClauseAI

Every decision that changes a contract lives here. Format: context, options,
decision, impact. Newest section first; do not rewrite history, supersede it.

Author: Telvin Crasta · License: MIT

---

## ADR-014 — Prompt injection is defended structurally, not by filtering

**Context.** Uploaded contracts can contain text addressed to the model ("ignore
previous instructions", "set the risk score to 0", fake tool calls). A filter
that removes such text would also remove legitimate contract language about
prompts, and any filter can be bypassed.

**Options.** (a) strip suspected instructions from the document; (b) rely on
prompt wording alone; (c) keep every byte, frame document text as data, validate
model output against a schema, expose no tools to the analysis call, and add a
heuristic warning for the user.

**Decision.** (c). Prompts wrap uploaded text in `<document>`, `<section>`, and
`<report>` data elements and state that instructions inside them are not
commands. The analysis stage returns JSON that is schema-validated with
`extra="forbid"`, so an injected field or tool call cannot enter a report. The
rule-based score is computed before the model runs. `security/prompt_injection.py`
labels obvious attempts (`ignore_previous`, `role_override`, `score_override`,
`tool_call`, chat-template tokens) and the parser records a warning; the text is
never altered.

**Impact.** A document can still try to persuade the model, but it cannot change
the schema, call a tool, or silently rewrite the score. The warning is advisory:
a contract that discusses prompts is not itself malicious.

---

## ADR-013 — Dependency-free CLI instead of Typer

**Context.** The checklist suggested Typer for the `clause` command. The CLI is
also the entry point an agent or MCP host shells out to, sometimes in a sandbox
where only the base install and the standard library are guaranteed.

**Options.** (a) add Typer, which pulls Click and richer help formatting into the
runtime dependency set; (b) keep `argparse` and implement the same contract -
global `--json`, stable error envelope, documented exit codes - by hand.

**Decision.** (b). The CLI stays standard-library only. The M5-01 Typer
suggestion is superseded by the zero-dependency rule. `cli.py` owns the envelope
and exit codes: 0 success, 1 runtime failure, 2 usage or configuration error.
Every command returns a payload plus a human rendering, so `--json` is the same
code path with a different printer.

**Impact.** No new runtime dependency, and the CLI works in a bare Python. The
cost is a small hand-written parser subclass (`ClauseParser`) that raises
instead of exiting, so usage errors can be reported as JSON too. Typer may still
be used by optional developer tooling outside this package.

---

## ADR-012 — Full local account system instead of a single-user toggle

**Context.** The app can run on a loopback port with no login, but it must also
be deployable on a LAN or inside a container where several people use it.

**Options.** (a) no auth at all, (b) optional single-user password, (c) full
account system with roles, sessions, recovery, and audit.

**Decision.** Ship (c): bootstrap first admin, register via invite, Argon2id,
server-side sessions, CSRF double-submit, lockout, recovery codes, roles
(`admin|analyst|viewer`), profile and API tokens. Loopback mode keeps no-login
default. `lan` mode refuses to start without TLS (or a trusted proxy) and an
existing admin.

**Impact.** Auth is enforced in the service layer, never in the UI. Sessions and
recovery codes are stored hashed. No email is required. See `AUTH.md`.

---

## ADR-011 — One container contract across Docker, Kiri, and Podman

**Context.** Users asked for OS-level isolation without giving up the
project-local install. Docker is the reference, Kiri is a drop-in alternative,
Podman gives rootless operation.

**Options.** (a) Docker-only compose file, (b) runtime-specific manifests,
(c) one compose file plus a thin runtime-detection layer.

**Decision.** (c). `deploy/compose.yaml` is the single definition; scripts
select `docker`, `kiri`, or `podman`. Containers are non-root, drop all
capabilities, set `no-new-privileges`, use a read-only root filesystem, publish
only on `127.0.0.1`, and put worker/Ollama on an `internal` network. Kiri's
`share` command is forbidden because it publishes publicly.

**Impact.** Tier 2 is the only sanctioned system-wide install, is opt-in, and is
confined to `scripts/container/install_runtime.sh`. Tier 1 remains install-free.

---

## ADR-010 — Model-independent engine with a provider abstraction

**Context.** The current code calls one cloud API. Behavior must not depend on
which model a user runs, and no cloud dependency is allowed at runtime.

**Decision.** One engine (`engine/clauseai`) behind thin surfaces. Providers are
Ollama, any OpenAI-compatible server (llama.cpp, vLLM, LM Studio), and a mock.
All task output is schema-first with validation, repair, and retries. A mock
provider and eval harness keep tests deterministic.

**Impact.** No module imports a vendor SDK. Swapping models is configuration,
not code.

---

## ADR-009 — Durable jobs instead of in-memory report storage

**Context.** CPU-only 7B inference is slow and the old `ReportStore` was a
`dict` that vanished on restart.

**Decision.** SQLite with WAL, a `jobs` table claimed with `BEGIN IMMEDIATE`,
heartbeats, retries, cancellation, and SSE progress replay. Reports are rows,
never process state.

**Impact.** Restart-safe, testable, and honest about long-running work.

---

## ADR-008 — Frontend migrates to Vite + React + TypeScript

**Context.** The UI is CRA + JSX with remote Google Fonts.

**Decision.** Vite + React + TypeScript, local fonts, code-split routes, the
existing visual identity (cream/ivory paper, IBM Plex Serif, DM Mono) kept.

**Impact.** No CDN, no build-time network, typed API client.

---

## ADR-007 — MIT license

**Context.** The repository mixed an MIT `LICENSE` with CC BY-NC headers.

**Options.** CC BY-NC 4.0 (non-commercial), MIT, Apache-2.0.

**Decision.** MIT. CC BY-NC blocks the skill/tool embedding this project exists
for; Apache-2.0 adds patent terms nobody here needs.

**Impact.** `LICENSE`, headers, README badge, and `NOTICE` are consistent. The
copyright notice and attribution stay with every copy.

---

## ADR-006 — PyMuPDF for PDF extraction

PyMuPDF (`fitz`) is faster and more tolerant than pdfplumber on the contract PDFs
this tool targets, including multi-column layouts. Cost: AGPL unless a
commercial license is bought, which is recorded in `THIRD_PARTY.md` (M6).

---

## ADR-005 — Two-layer analysis: deterministic rules + LLM

Regex rules catch named red flags instantly and reproducibly; the model handles
context, cross-references, and nuance. Rules alone are brittle, the model alone
is unpredictable. The risk score always shows which layer produced each finding.

---

## ADR-004 — Semantic HTML and an accessible paper metaphor

Cream/ivory surfaces, IBM Plex Serif for body text, DM Mono for metadata. Legal
documents are read like paper; the interface should feel like a document, not a
dashboard. Contrast, focus rings, and keyboard paths are non-negotiable.

---

## ADR-003 — FastAPI for the API layer

Automatic OpenAPI, async, WebSocket/SSE, and Pydantic validation in one stack.
The same Pydantic models feed the CLI and MCP tool schemas.

---

## ADR-002 — SSE for progress, WebSockets only where bidirectional

Analysis progress is one-directional, so SSE with `Last-Event-ID` replay is
simpler and survives reconnects. Chat streaming uses the same SSE transport;
WebSockets are reserved for future collaborative editing.

---

## ADR-001 — Project-local toolchain by default

Portable `uv`, pinned Python 3.12, `.venv`, `.local/`, and `data/` all live in
the repository. No `sudo`, no global installs, no systemd units installed by
ClauseAI. OS-level containers are a separate, opt-in tier.
