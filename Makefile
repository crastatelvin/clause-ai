# ClauseAI — project-local operations.
# Every target resolves inside the repository. No sudo, no global installs.

SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

CLAUSE_HOME := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
VENV := $(CLAUSE_HOME)/.venv
PY := $(VENV)/bin/python

.PHONY: help onboard doctor status dev provider api web worker test lint \
        verify verify-full offline-check isolation stop clean-local backup restore \
        delete-all containers build-containers verify-containers up down ps logs shell \
        container-doctor container-backup install-runtime

help: ## Show targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

onboard: ## First-run setup (toolchain, config, model, admin)
	@./scripts/isolated/onboard.sh $(ARGS)

doctor: ## Check toolchain, ports, provider, models, database
	@./scripts/isolated/doctor.sh

status: ## Show progress and the next checklist item
	@./scripts/status.sh

dev: ## Start provider, API, and web with live reload
	@./scripts/isolated/start.sh all

provider: ## Start only the local model runtime
	@./scripts/isolated/start.sh provider

api: ## Start only the API
	@./scripts/isolated/start.sh api

web: ## Start only the web UI
	@./scripts/isolated/start.sh web

worker: ## Start the background job worker
	@$(PY) -m clauseai.worker

stop: ## Stop everything started by make dev
	@./scripts/isolated/stop.sh

test: ## Run the test suite
	@$(VENV)/bin/pytest -c $(CLAUSE_HOME)/engine/pyproject.toml $(CLAUSE_HOME)/tests -q

lint: ## Ruff + mypy
	@$(VENV)/bin/ruff check $(CLAUSE_HOME)
	@$(VENV)/bin/mypy $(CLAUSE_HOME)/engine/clauseai

verify: ## Fast acceptance checks
	@./scripts/verify.sh --fast

verify-full: ## Full acceptance checks (adds web build, integration, offline scan)
	@./scripts/verify.sh --full

offline-check: ## Prove the system works with no network egress
	@./scripts/isolated/offline_check.sh

bench: ## Benchmark parse, rules, mock LLM, and chat latency
	@./scripts/isolated/bench.sh

audit: ## Audit dependencies and regenerate the licence inventory
	@./scripts/isolated/audit.sh

isolation: ## Validate the project-local contract
	@./scripts/isolated/verify_isolation.sh

backup: ## Backup the database, documents, and config
	@./scripts/isolated/backup.sh create

restore: ## Restore a backup: make restore FILE=backups/clauseai-....tar.gz
	@test -n "$(FILE)" || { echo "usage: make restore FILE=backups/clauseai-....tar.gz" >&2; exit 2; }
	@./scripts/isolated/backup.sh restore "$(notdir $(FILE))" --yes

delete-all: ## Delete all rows and user files (requires CONFIRM=DELETE_ALL_DATA)
	@test "$(CONFIRM)" = "DELETE_ALL_DATA" || { echo "refusing: pass CONFIRM=DELETE_ALL_DATA" >&2; exit 2; }
	@./scripts/isolated/backup.sh delete-all --yes

containers: ## Tier 2: build and start the container stack
	@./scripts/container/up.sh $(ARGS)

up: containers ## Alias for containers

down: ## Stop the container stack (data stays in data/)
	@./scripts/container/down.sh $(ARGS)

ps: ## Show container status
	@./scripts/container/ps.sh

logs: ## Follow container logs: make logs ARGS="api --tail 100"
	@./scripts/container/logs.sh $(ARGS)

shell: ## Shell into a service: make shell ARGS=worker
	@./scripts/container/shell.sh $(ARGS)

container-doctor: ## Diagnose runtime, compose config, and disk
	@./scripts/container/doctor.sh

container-backup: ## Back up container data via the host backup script
	@./scripts/container/backup.sh

install-runtime: ## Show the official runtime install command
	@./scripts/container/install_runtime.sh $(ARGS)

build-containers: ## Build the container images without starting them
	@./scripts/container/build.sh $(ARGS)

verify-containers: ## Validate compose and Dockerfile hardening
	@./scripts/container/verify.sh

clean-local: ## Remove generated project-local state (keeps sources)
	@rm -rf $(CLAUSE_HOME)/.local/run $(CLAUSE_HOME)/.local/logs \
	        $(CLAUSE_HOME)/.local/cache $(CLAUSE_HOME)/data/exports \
	        $(CLAUSE_HOME)/backups
	@find $(CLAUSE_HOME) -name '__pycache__' -type d -prune -exec rm -rf {} +
	@echo "removed generated state; .venv, models, and data/*.db kept (use clean-all to wipe)"
