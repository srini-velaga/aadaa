.PHONY: doctor setup
doctor:
	@sh scripts/doctor.sh

setup:
	pnpm install --frozen-lockfile
	uv sync --locked --all-packages
	@test -e .env || (umask 077 && cp -n .env.example .env)

.PHONY: build-api build-worker
build-api: PORT = 8000
build-worker: PORT = 8001
build-api build-worker:
	docker build -f infrastructure/python.Dockerfile --build-arg SERVICE=$(@:build-%=%) \
		--build-arg PORT=$(PORT) -t finance-$(@:build-%=%):local .

.PHONY: build-backup
build-backup:
	docker build -f infrastructure/backup.Dockerfile -t finance-backup:local .
	docker run --rm finance-backup:local .venv/bin/python -c "import database.backup"

.PHONY: smoke-services
smoke-services:
	sh scripts/smoke-services.sh

.PHONY: check-api check-worker
check-api check-worker:
	.venv/bin/ruff check services/$(@:check-%=%) packages tests/services
	.venv/bin/ruff format --check services/$(@:check-%=%) packages tests/services
	.venv/bin/mypy services/$(@:check-%=%)/src packages/financial-core/src packages/providers/src packages/service-runtime/src tests/services
	.venv/bin/pytest -q tests/services

.PHONY: generate-client check-client build-web check-web
check-client: CLIENT_ARGS = --check
generate-client check-client:
	.venv/bin/python -c 'import json; from finance_api import app; print(json.dumps(app.openapi(), sort_keys=True))' | \
		node packages/api-client/generate.mjs $(CLIENT_ARGS)

build-web:
	pnpm --filter @finance/web build

check-web:
	pnpm --filter @finance/web lint
	pnpm --filter @finance/web format
	pnpm --filter @finance/web typecheck
	pnpm --filter @finance/web test

.PHONY: dev dev-api dev-worker dev-web db-up db-down down
dev dev-api dev-worker dev-web db-up db-down down:
	@uv run --no-sync --env-file .env python scripts/dev.py $@

.PHONY: check-dev
check-dev:
	.venv/bin/python scripts/check_dev.py

PY_SOURCES = database services packages scripts tests
PRETTIER = pnpm --filter @finance/web exec prettier
WEB_SOURCES = app proxy.ts *.mjs package.json tsconfig.json ../../packages/api-client/generate.mjs ../../packages/api-client/package.json

.PHONY: lint format typecheck test check build smoke smoke-web
lint:
	.venv/bin/ruff check $(PY_SOURCES)
	.venv/bin/ruff format --check $(PY_SOURCES)
	pnpm --filter @finance/web lint
	$(PRETTIER) --check $(WEB_SOURCES)

format:
	.venv/bin/ruff format $(PY_SOURCES)
	$(PRETTIER) --write $(WEB_SOURCES)

typecheck:
	.venv/bin/mypy database services/*/src packages/financial-core/src packages/providers/src packages/service-runtime/src scripts tests
	pnpm --filter @finance/web typecheck

test:
	.venv/bin/python -m pytest -q tests
	pnpm --filter @finance/web test

check: lint typecheck test check-client
build: build-api build-worker build-backup build-web

smoke:
	@uv run --no-sync --env-file .env python tests/smoke.py

smoke-web:
	@sh scripts/smoke-web.sh

# Use ENV_FILE=.env.demo to set up a hosted database. See docs/deployment.md.
ENV_FILE ?= .env
ALEMBIC = alembic -c database/alembic.ini

.PHONY: db-migrate db-rollback
db-migrate:
	uv run --no-sync --env-file $(ENV_FILE) $(ALEMBIC) upgrade head

# Always local, because it can delete data. A shell value overrides the file.
db-rollback:
	POSTGRES_HOST=127.0.0.1 uv run --no-sync --env-file .env $(ALEMBIC) downgrade -1

.PHONY: db-seed
db-seed:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.seed

# Deletes uploaded CSV files after their 24 hours. The bank worker does it too. See ADR 0014.
.PHONY: db-expire-imports
db-expire-imports:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.imports

# For databases seeded before the sample names became readable. Safe to repeat.
.PHONY: db-rename-samples
db-rename-samples:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.rename_samples

# For databases seeded with an older sample year. Safe to repeat.
.PHONY: db-update-samples
db-update-samples:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.update_samples

# Suites that start PostgreSQL have no test_ prefix, so plain pytest skips them.
PROVIDER_TESTS = $(shell find tests/providers -name '*.py' 2>/dev/null)
DATABASE_TESTS = tests/finance $(if $(PROVIDER_TESTS),tests/providers)
POSTGRES_TESTS = $(shell find tests -name 'postgres*.py')
# These wait for containers and browsers most of the time. Each test has its own.
PARALLEL = -n 4

.PHONY: check-database
check-database:
	.venv/bin/ruff check database packages/financial-core packages/providers $(DATABASE_TESTS)
	.venv/bin/ruff format --check database packages/financial-core packages/providers $(DATABASE_TESTS)
	.venv/bin/mypy database packages/financial-core/src packages/providers/src packages/service-runtime/src services/*/src $(DATABASE_TESTS)
	.venv/bin/python -m pytest -q $(DATABASE_TESTS)
	.venv/bin/python -m pytest -q $(PARALLEL) $(POSTGRES_TESTS) -k "not browser"

# Creates the logins of the private sync worker and the webhook receiver. See ADR 0018.
.PHONY: db-worker
db-worker:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.provision_worker

# Prints one person's activity log. OWNER is their random ID. See ADR 0031.
.PHONY: activity
activity:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.activity $(OWNER)

# Creates the login that may only read what the usage numbers count. See ADR 0032.
.PHONY: db-usage
db-usage:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.provision_usage

# Prints how many people used what. PERIOD can be "2026-12-01 2026-12-31".
.PHONY: usage
usage:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.usage $(PERIOD)

# Prints what each person costs, such as ARGS="2026-12 --google-bill 1.20". ADR 0033.
.PHONY: costs
costs:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.costs $(ARGS)

# After restoring a backup, repeats the deletions and disconnects that it undid. See ADR 0022.
.PHONY: db-after-restore
db-after-restore:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.erasure --owners $(OWNERS) --connections $(CONNECTIONS)

# The nightly backup and its restore. See docs/backups.md.
.PHONY: backup-key db-backup db-restore db-reconnect
backup-key:
	@uv run --no-sync python -m database.restore key

# Creates the read-only login of the backup.
db-backup:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.provision_backup

# Loads the file COPY into an empty database.
db-restore:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.restore load "$(COPY)"

# In a new Supabase project, gives USER_ID the data that COPY lists for their email.
db-reconnect:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.restore reconnect "$(COPY)" $(USER_ID)

# Links a pretend bank in Plaid's free Sandbox. Needs Docker and .env.plaid. See ADR 0021.
.PHONY: check-plaid-sandbox
check-plaid-sandbox:
	uv run --no-sync --env-file .env.plaid python -m pytest -q -s --tb=line --show-capture=no \
		tests/finance/sandbox_plaid.py

# The private environment only. See docs/private-environment.md.
.PHONY: db-private db-invite check-private
db-private:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.provision_private

# Opens an empty set of accounts to USER_ID, once their authenticator is set up.
db-invite:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.invite $(USER_ID)

# Uses the hosted sign-in and API with two test users, then deletes them.
check-private:
	uv run --no-sync --env-file $(ENV_FILE) python -m scripts.check_private

# Links pretend banks to a test user in the private environment, then has the hosted
# worker delete them. Needs .env.plaid, and a version that still uses Plaid's Sandbox.
# See docs/bank-updates.md.
.PHONY: check-bank-updates
check-bank-updates:
	uv run --no-sync --env-file .env.plaid --env-file $(ENV_FILE) python -m scripts.check_bank_updates

# Shows sign-in codes for a test user who links pretend banks by hand on real devices,
# then has the hosted worker delete them. Needs such a version too.
.PHONY: try-devices
try-devices:
	uv run --no-sync --env-file $(ENV_FILE) python -m scripts.try_devices

.PHONY: db-demo check-demo test-demo
db-demo:
	uv run --no-sync --env-file $(ENV_FILE) python -m database.provision_demo

check-demo: build-web test-demo

# One at a time. Chromium drops open requests, also local ones, when a network interface
# gets or loses an address, and other tests' containers can cause that on Linux.
test-demo:
	.venv/bin/python -m pytest -q $(POSTGRES_TESTS) -k browser

# Needs make build-web and Chromium. Runs every test_*.py kept beside the web code.
.PHONY: test-previews
test-previews:
	.venv/bin/python -m pytest -q $(PARALLEL) apps/web/app
