# Personal finance platform

A read-only personal finance tracker in development. Use synthetic data only.

## Prerequisites

Use a POSIX shell and GNU Make. Activate Node 24.24.0 (see .node-version),
pnpm 11.25.0, uv 0.9.28 and Python 3.14.2 (`uv python install 3.14.2`).
For integration checks install Docker with Compose and start the engine.
No cloud account or provider credentials are needed.

On macOS with Homebrew, install `colima docker docker-compose`, make the
Compose plugin discoverable per `brew info docker-compose`, and run
`colima start`. Check `docker info` and `docker compose version`.

## First checkout

Run from the repository root.

1. `make doctor` checks pinned tools and the Docker engine and plugin.
   Activate the pinned versions in your shell if a version comparison fails.
2. `make setup` installs both locked workspaces and creates .env if missing.
   This step also works without Docker. Preserve local overrides in .env.

See the [development decision](docs/adr/0001-monorepo-and-local-development.md)
for ownership and build boundaries.

## Python services

After setup, run `make check-api` and `make check-worker` for Ruff, strict
mypy, health tests and import boundaries. The API and worker share only
library packages. Keep the financial core standard-library only.

Run either service from the root with uv. Pass database settings via
.env and set POSTGRES_HOST if PostgreSQL runs outside loopback.

```sh
uv run --locked --env-file .env --package finance-api uvicorn finance_api:app --port 8000
uv run --locked --env-file .env --package finance-worker uvicorn finance_worker:app --port 8001
```

GET /healthz returns 200 independently of PostgreSQL. GET /readyz runs
SELECT 1 with a two-second timeout and returns 503 on database failure.
Both endpoints are operational checks outside the /v1 business API.

Build either image independently with `make build-api` or `make build-worker`.
After building both, leave ports 8000 and 8001 free and run `make smoke-services`.
This checks package isolation and tests database loss and recovery using a
disposable PostgreSQL container. No local database or provider keys are needed.

## Web and API client

With the pinned Node and pnpm versions, run `pnpm install --frozen-lockfile`
and `make build-web`. This uses the committed TypeScript client and needs
no Python environment, API server or database. Run
`pnpm --filter @finance/web start --hostname 127.0.0.1` and visit
http://127.0.0.1:3000. For development replace `start` with `dev`.

The overview starts empty. **Check API** requests /healthz from the Next.js
server on demand. Set API_BASE_URL in the server environment to override
http://127.0.0.1:8000. This checks process health only.

Run `make check-web` for ESLint, formatting, strict types and Vitest.
Keep data access behind @finance/api-client. After a Python contract change,
run `make setup`, then `make generate-client` and commit the updated
packages/api-client/index.ts. Run `make check-client` to compare it with
the in-memory FastAPI schema without writing files or starting services.
