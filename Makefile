# StayShare developer commands (main.md Section 9.2). PROTECTED: contract PR only.
SHELL := /bin/bash
DC := docker compose
# helper container: any service image has stayshare_common + DB drivers
TOOL := $(DC) run --rm --no-deps -v $(CURDIR)/scripts:/repo/scripts -v $(CURDIR)/db:/repo/db analytics-service
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

TOPIC ?= booking.requested
FILE ?=
ROLE ?= guest
N ?= 1
S ?= booking-worker

.PHONY: help env up down reset ps logs topics seed migrate event bad-event token smoke \
        venv test lint itest fe samples seed-data

help:  ## list commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

env:
	@[ -f .env ] || (cp .env.example .env && echo "created .env from .env.example")

up: env  ## build + start everything, wait until healthy
	$(DC) up -d --build --wait

down:  ## stop everything (keeps data)
	$(DC) down

reset:  ## stop everything and DELETE all data volumes
	$(DC) down -v

ps:  ## container status
	$(DC) ps

logs:  ## follow one service: make logs S=booking-worker
	$(DC) logs -f --tail 100 $(S)

topics:  ## (re)create Kafka topics
	$(DC) run --rm kafka-init

seed:  ## load seed data into MySQL + Mongo
	$(TOOL) python /repo/db/seed/load_seed.py

migrate:  ## apply db/mysql/migrations/*.sql
	$(TOOL) python /repo/scripts/migrate.py

event:  ## publish a sample event: make event TOPIC=booking.pending [FILE=/repo/scripts/samples/x.json]
	$(TOOL) python /repo/scripts/publish_event.py --topic $(TOPIC) $(if $(FILE),--file $(FILE))

bad-event:  ## publish a malformed event (should land in dlq.events)
	$(TOOL) python /repo/scripts/publish_event.py --topic $(TOPIC) --bad

token:  ## print a JWT: make token ROLE=host N=3
	@$(TOOL) python /repo/scripts/make_token.py --role $(ROLE) -n $(N) 2>/dev/null

smoke:  ## end-to-end Phase 1 smoke test (needs make up + make seed)
	./scripts/smoke.sh

venv:  ## local Python env for tests/lint (needs Python 3.11+)
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements-dev.txt

test:  ## unit tests: shared library + every service (no Docker needed)
	cd shared && ../$(PY) -m pytest -q -p no:cacheprovider
	@set -e; for d in services/*/; do echo "== $$d"; (cd $$d && ../../$(PY) -m pytest -q -p no:cacheprovider); done

lint:  ## ruff
	$(PY) -m ruff check .

itest:  ## integration tests (needs make up + make seed)
	$(PY) -m pytest -q -p no:cacheprovider -m integration tests/e2e

fe:  ## run the frontend dev server on :5173
	cd frontend && npm install && npm run dev

samples:  ## regenerate scripts/samples/*.json from the seed
	$(PY) scripts/make_samples.py

seed-data:  ## regenerate db/seed/data/*.json (contract PR only: changes the benchmark pool)
	$(PY) db/seed/generate_seed.py
