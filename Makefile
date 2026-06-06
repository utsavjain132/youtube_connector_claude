# youtube-music-mcp — common dev & deploy tasks.
#
# Usage: `make <target>` (run from the project root in Git Bash / WSL).
# PY points at the project venv interpreter (Windows layout).

PY := .venv/Scripts/python.exe
IMAGE := youtube-music-mcp

.DEFAULT_GOAL := help

.PHONY: help install run inspector fmt lint type test check docker-build docker-run \
        railway-up railway-logs railway-vars railway-domain clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

## --- Dev ---------------------------------------------------------------

install: ## Create/refresh the venv and install the project + dev deps
	py -3.12 -m venv .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[dev]"

run: ## Run the server locally (Streamable HTTP at /mcp)
	$(PY) -m app.server

inspector: ## Launch the MCP Inspector (point it at http://localhost:8000/mcp)
	npx @modelcontextprotocol/inspector

## --- Quality gates -----------------------------------------------------

fmt: ## Auto-format with ruff
	$(PY) -m ruff format .
	$(PY) -m ruff check . --fix

lint: ## Lint + format check (no changes)
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

type: ## Strict type-check the app package
	$(PY) -m mypy --strict app

test: ## Run the test suite
	$(PY) -m pytest

check: lint type test ## Run all gates (the Definition of Done)

## --- Docker ------------------------------------------------------------

docker-build: ## Build the production image
	docker build -t $(IMAGE):latest .

docker-run: ## Run the image locally on :8000 (reads .env)
	docker run --rm -p 8000:8000 --env-file .env -e PORT=8000 $(IMAGE):latest

## --- Railway -----------------------------------------------------------

railway-up: ## Deploy current code to Railway
	railway up

railway-logs: ## Tail deployment logs
	railway logs

railway-vars: ## List service variables
	railway variables

railway-domain: ## Generate / show the public domain
	railway domain

## --- Housekeeping ------------------------------------------------------

clean: ## Remove caches and build artifacts
	rm -rf .mypy_cache .ruff_cache .pytest_cache build dist *.egg-info
