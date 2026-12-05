<div align="center">

# ⚖️ CLAUSE AI

### Local-first contract risk analysis — your documents never leave the machine

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18.x-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![Local models](https://img.shields.io/badge/LLM-Ollama_%7C_llama.cpp-1e8449?style=for-the-badge)](https://ollama.com/)
[![Offline](https://img.shields.io/badge/Runtime-Offline-c0392b?style=for-the-badge)](#-offline-and-isolation)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge)](LICENSE)

<br/>

> **CLAUSE** reads a contract and turns it into a structured risk report:
> deterministic red-flag rules, a 0–100 weighted score, missing-protection
> detection, and optional reasoning from a **local** language model. No cloud
> API, no API key, no telemetry, no document upload to a third party.

</div>

---

## 📋 Table of Contents

- [Status](#-status)
- [Overview](#-overview)
- [Architecture](#-architecture)
- [Project Structure](#-project-structure)
- [Quick Start](#-quick-start)
- [Engine Usage](#-engine-usage)
- [Configuration](#-configuration)
- [Testing](#-testing)
- [Offline and Isolation](#-offline-and-isolation)
- [Roadmap](#-roadmap)
- [Documentation](#-documentation)
- [License](#-license)

---

## 🚦 Status

The project is migrating from a cloud-only prototype to a fully local product.
The **analysis engine is complete**; the API, web app, CLI, MCP server, and
account system are being built on top of it.

| Layer | State |
|---|---|
| Parsing, clauses, rules, scoring | ✅ implemented |
| Local LLM analysis (single-pass + map-reduce) | ✅ implemented |
| Streaming chat service | ✅ implemented |
| Provider abstraction (Ollama, OpenAI-compatible, mock) | ✅ implemented |
| FastAPI app, persistence, jobs, auth | 🚧 M2 |
| Vite/TypeScript web app | 🚧 M4 |
| CLI, MCP server, agent skill | 🚧 M5 |
| Containers and release packaging | 🚧 M6 |

The ordered plan and live progress live in
[`IMPLEMENTATION_CHECKLIST.md`](./IMPLEMENTATION_CHECKLIST.md).

---

## ⚖️ Overview

Most people sign contracts they do not fully understand. CLAUSE extracts the
structure, flags known traps, and explains what to negotiate — locally.

The engine has two layers:

1. **Deterministic rules** — 18 curated legal red flags across 7 dimensions,
   with exact character offsets, section context, explanations, and suggested
   language. Rules run in milliseconds and always produce the same result.
2. **Local model reasoning** — an optional stage that summarizes the document,
   ranks concerns, and proposes negotiation leverage. Any model failure
   degrades the report to a rules-only result instead of losing it.

Supported inputs: **PDF, DOCX, TXT, Markdown**. Output is a typed JSON report
validated against a versioned schema.

Highlights:

- Position-aware findings: every risk carries `start`/`end` offsets and the
  nearest section heading.
- Missing-protection detection: liability cap, termination notice, IP
  carve-outs, confidentiality, governing law, and more.
- Token-budgeted prompts: single pass when the contract fits, map-reduce when
  it does not, with recorded coverage.
- Provider-neutral: Ollama, llama.cpp, LM Studio, vLLM, LocalAI, or a
  deterministic mock for tests.
- Graceful degradation: malformed model output is repaired, retried, or
  reported as an LLM error while the deterministic report survives.

---

## 🏗️ Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                        engine/clauseai                       │
│                                                              │
│  parsing ──► analysis ──► services ──► models (schemas)      │
│  PDF/DOCX     clauses       analyze      Report              │
│  TXT/MD       rules         chat         RiskFinding         │
│               scoring       prompts      AIAnalysis          │
│                                                              │
│  llm: base protocol · ollama · openai_compat · mock · router │
│       structured output · JSON repair · token budget         │
└──────────────────────────────────────────────────────────────┘
              │                              │
              ▼                              ▼
     Ollama / llama.cpp              Future API · CLI · MCP
     (loopback only)                 (M2 / M5)
```

The engine never imports a vendor SDK. Providers implement one protocol, and
switching models is a configuration change, not a code change.

---

## 📁 Project Structure

```
clause-ai/
├── engine/clauseai/          # installable engine package
│   ├── analysis/             # clauses, rules, scoring
│   ├── llm/                  # providers, router, structured output, budget
│   ├── parsing/              # PDF, DOCX, text extraction
│   ├── prompts/              # versioned prompt templates
│   ├── services/             # analysis and chat pipelines
│   ├── rules/core.yaml       # 18 rules + required protections
│   ├── config.py             # layered settings
│   └── models.py             # report and domain schemas
├── config/                   # committed app + model routing defaults
├── scripts/isolated/         # bootstrap, start/stop, doctor, smoke, verify
├── tools/                    # pinned tool versions and checksums
├── tests/                    # unit, provider contract, integration
├── frontend/                 # legacy UI, replaced in M4
├── sample_docs/              # sample NDA and employment contract
├── docs/                     # plan, decisions, auth, deployment, onboarding
├── IMPLEMENTATION_CHECKLIST.md
└── Makefile
```

Generated state stays inside the repository and is gitignored: `.venv/`,
`.local/`, `data/`, and `config/*.local.yaml`.

---

## 🚀 Quick Start

Requirements: Linux or macOS, Python 3.12 (installed project-locally), and
about 10–20 GB of free disk for the toolchain and a 7B model. No `sudo`.

```bash
git clone https://github.com/crastatelvin/clause-ai.git
cd clause-ai

# 1. Portable uv + Python 3.12 + .venv + dependencies
./scripts/isolated/bootstrap_tools.sh

# 2. Portable Ollama (checksum-verified, no system service)
./scripts/isolated/install_ollama.sh

# 3. Start the local model runtime on 127.0.0.1:11435
source scripts/isolated/env.sh
./scripts/isolated/start.sh provider

# 4. Pull models once (network needed only for this step)
.local/ollama/bin/ollama pull qwen2.5:7b-instruct-q4_K_M
.local/ollama/bin/ollama pull qwen2.5:3b-instruct-q4_K_M
.local/ollama/bin/ollama pull nomic-embed-text

# 5. End-to-end smoke test against the sample NDA
./scripts/isolated/smoke_llm.sh
```

The smoke script exits `0` with a `SKIP` line when the provider or model is
missing, so it is safe to run before setup is complete. A successful run writes
`.local/reports/smoke_report.json` and prints the score, finding count, LLM
status, and duration.

Rules-only analysis works without any model:

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
from clauseai.models import AnalysisOptions
from clauseai.services import analyze_bytes

data = Path("sample_docs/sample_nda.txt").read_bytes()
report = analyze_bytes(data, "sample_nda.txt", AnalysisOptions(use_llm=False))
print(report.risk_score.level, report.risk_score.overall)
print(len(report.risks), "findings")
PY
```

CPU inference is slow. The 3B model is a reasonable default for quick checks:

```bash
CLAUSE_MODEL_ANALYSIS=qwen2.5:3b-instruct-q4_K_M ./scripts/isolated/smoke_llm.sh
```

Useful commands:

| Command | Purpose |
|---|---|
| `make doctor` | Check toolchain, ports, provider, models, data |
| `make status` | Show progress and the next checklist item |
| `make test` | Run the engine test suite |
| `make verify` | Lint, types, fast tests, isolation contract |
| `make stop` | Stop provider/API/web processes started by the scripts |

---

## 🧠 Engine Usage

The public entry points are in `clauseai.services`:

```python
from clauseai.models import AnalysisOptions
from clauseai.services import analyze_bytes, stream_chat

report = analyze_bytes(
    data,
    "contract.pdf",
    AnalysisOptions(depth="balanced", use_llm=True),
    router=router,  # optional; omit for rules-only
)

for event in stream_chat(report, history, "Which clauses are riskiest?", router=router):
    if event.type == "token":
        print(event.text, end="")
```

- `AnalysisOptions.use_llm=False` or `depth="fast"` skips the model.
- `depth="balanced"` runs the model when a router is supplied.
- Reports always include provenance: app version, rule-pack version, prompt
  version, provider, model, duration, and coverage.

---

## ⚙️ Configuration

Defaults are committed and layered:

| File | Purpose |
|---|---|
| `config/app.yaml` | Application, limits, logging, access mode |
| `config/models.yaml` | Providers, task routing, model names, context sizes |
| `config/local.yaml` | Local overrides (gitignored) |

Precedence: file defaults → `config/local.yaml` → environment → database
(once persistence lands). Useful environment overrides:

```bash
CLAUSE_MODEL_ANALYSIS=qwen2.5:3b-instruct-q4_K_M
CLAUSE_OLLAMA_URL=http://127.0.0.1:11435
CLAUSE_OFFLINE=1
```

Provider base URLs must be loopback while `CLAUSE_OFFLINE=1`. External URLs are
rejected at configuration time.

---

## 🧪 Testing

```bash
make verify              # lint + types + fast tests + isolation
./scripts/verify.sh --full   # adds integration tests and the offline scan
.venv/bin/pytest tests -q
```

The suite covers:

- settings layering and offline URL rejection
- parsing (text, DOCX, PDF where fixtures exist)
- clause offsets and section extraction
- all 18 rules and missing-protection detection
- scoring boundaries and dimension totals
- JSON repair and structured-output fallback
- token budgeting and coverage
- Ollama/OpenAI-compatible provider contracts with `respx`
- end-to-end analysis with the deterministic mock provider
- streaming chat, history truncation, stop handling, and citations

Real-model checks are opt-in: `pytest -m llm` or the smoke script.

---

## 🔒 Offline and Isolation

- No cloud LLM SDK and no runtime API key.
- Every path resolves inside the repository; scripts refuse to run as root.
- Provider and app ports bind to `127.0.0.1` by default.
- `scripts/isolated/offline_scan.sh` rejects non-loopback URLs in runtime code
  and configuration; bootstrap download hosts are allowlisted explicitly.
- Model weights are pulled during setup, never by the application.
- Container deployment (Docker, Kiri, rootless Podman) is optional and lives
  behind the same contract; see [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md).

See [`docs/ISOLATED_SETUP.md`](./docs/ISOLATED_SETUP.md) for the full
project-local toolchain contract.

---

## 🗺️ Roadmap

| Milestone | Scope |
|---|---|
| M1 | Local LLM core ✅ |
| M2 | SQLite persistence, durable jobs, FastAPI, full auth |
| M3 | Rule engine v2, retrieval, grounded chat, evaluation |
| M4 | Vite + TypeScript product UI |
| M5 | CLI, MCP server, portable agent skill |
| M6 | Hardening, containers, docs, release |

The checklist is the source of truth, with one commit per item and an
acceptance command for each.

---

## 📚 Documentation

| Document | Purpose |
|---|---|
| [`IMPLEMENTATION_CHECKLIST.md`](./IMPLEMENTATION_CHECKLIST.md) | Ordered tasks and live status |
| [`PLAN_LOCAL_FIRST.md`](./PLAN_LOCAL_FIRST.md) | Product vision and migration plan |
| [`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md) | Code-level design |
| [`docs/ISOLATED_SETUP.md`](./docs/ISOLATED_SETUP.md) | Project-local toolchain |
| [`docs/DECISIONS.md`](./docs/DECISIONS.md) | Architecture decision records |
| [`docs/AUTH.md`](./docs/AUTH.md) | Account and session design |
| [`docs/ONBOARDING.md`](./docs/ONBOARDING.md) | CLI and web first-run setup |
| [`docs/DEPLOYMENT.md`](./docs/DEPLOYMENT.md) | Container topology |
| [`docs/EXECUTION_PROTOCOL.md`](./docs/EXECUTION_PROTOCOL.md) | Resume rules and invariants |

---

## License

MIT — see [LICENSE](./LICENSE) and [NOTICE](./NOTICE). ClauseAI is a tool, not
legal advice.

Built by **[Telvin Crasta](https://github.com/crastatelvin)**.
