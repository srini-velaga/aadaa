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

.PHONY: smoke-services
smoke-services:
	sh scripts/smoke-services.sh

.PHONY: check-api check-worker
check-api check-worker:
	.venv/bin/ruff check services/$(@:check-%=%) packages tests/services
	.venv/bin/ruff format --check services/$(@:check-%=%) packages tests/services
	.venv/bin/mypy services/$(@:check-%=%)/src packages/financial-core/src packages/providers/src packages/service-runtime/src tests/services
	.venv/bin/pytest -q tests/services -k '$(@:check-%=%) or boundaries'
