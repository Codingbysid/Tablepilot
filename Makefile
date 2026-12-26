.PHONY: setup up down migrate seed-demo test e2e check

ifneq (,$(wildcard .env))
include .env
export
endif

COMPOSE := $(shell if docker compose version >/dev/null 2>&1; then echo "docker compose"; else echo "docker-compose"; fi)
VENV_BIN := $(shell if [ -d apps/api/.venv/bin ]; then echo apps/api/.venv/bin; else echo ""; fi)
PYTHON := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/python,python3)
PIP := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/pip,pip)
ALEMBIC := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/alembic,alembic)
PYTEST := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/pytest,pytest)
RUFF := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/ruff,ruff)
MYPY := $(if $(VENV_BIN),$(CURDIR)/$(VENV_BIN)/mypy,mypy)

setup:
	@cp -n .env.example .env || true
	@if [ ! -d apps/api/.venv ]; then python3 -m venv apps/api/.venv; fi
	@cd apps/api && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -r requirements.txt
	@cd apps/web && if [ -f package-lock.json ]; then npm ci; else npm install; fi

up:
	@$(COMPOSE) up -d postgres
	@echo "Waiting for Postgres..."
	@until $(COMPOSE) exec -T postgres pg_isready -U tablepilot -d tablepilot; do sleep 1; done
	@echo "Postgres is ready. Start API, worker, and web in separate terminals."

down:
	@$(COMPOSE) stop

migrate:
	@cd apps/api && $(ALEMBIC) upgrade head

seed-demo:
	@cd apps/api && $(PYTHON) -m app.scripts.seed_demo

test:
	@cd apps/api && $(PYTEST) -v

e2e:
	@cd apps/web && npx playwright test

check:
	@cd apps/api && $(RUFF) check . && $(MYPY) app && $(PYTEST) -v
	@cd apps/web && npm run lint && npm run typecheck && npm run build
