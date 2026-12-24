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

Run either local service from the root with Make. The launcher loads
`.env` and connects to loopback PostgreSQL. Only the API receives
`PRIVATE_DB_*` and `DEMO_DB_*` settings. Keep these credentials out of
the web application's environment files.

```sh
make dev-api
make dev-worker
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

The overview shows Balance unavailable until the [local demo](#local-checking-demo)
is configured. **Check API** requests /healthz from the Next.js
server on demand. Set API_BASE_URL in the server environment to override
http://127.0.0.1:8000. This checks process health only.

Run `make check-web` for ESLint, formatting, strict types and Vitest.
Keep data access behind @finance/api-client. After a Python contract change,
run `make setup`, then `make generate-client` and commit the updated
packages/api-client/index.ts. Run `make check-client` to compare it with
the in-memory FastAPI schema without writing files or starting services.

## Local development

After `make doctor` and `make setup`, run `make dev` from the repository root.
Compose starts PostgreSQL 17 on 127.0.0.1:5432, waits up to 30 seconds for
container health and verifies `SELECT 1` from the host. The native apps then
bind to loopback. Open [the overview](http://127.0.0.1:3000) and use
[API readiness](http://127.0.0.1:8000/readyz) and
[worker readiness](http://127.0.0.1:8001/readyz) to check connectivity.

| Command | Effect |
| --- | --- |
| `make dev` | Run all three apps in the foreground with PostgreSQL |
| `make dev-web` | Run Next.js alone with hot reload |
| `make dev-api` / `make dev-worker` | Run one Python service. Restart after Python edits |
| `make db-up` / `make db-down` | Start or stop the database independently |
| `make down` | Stop supervised apps and Compose in this project, preserving the volume |

Ctrl-C stops the foreground group. If a child exits, its siblings stop too.
A database already running before `make dev` stays running in either case.
For separate terminals, start with `make db-up` and run each app individually.
Use `make down` from the same checkout with the same Compose project name.

### Troubleshooting

- For a port conflict, stop the existing listener yourself or set WEB_PORT,
  API_PORT, WORKER_PORT or POSTGRES_PORT in .env. Shell values take precedence.
  For example, `WEB_PORT=3100 make dev`. Use distinct free ports.
- If the engine is unavailable, start Docker or run `colima start`. Check
  `docker compose --env-file .env -f infrastructure/compose.yaml logs db`.
- The named pgdata volume retains the credentials set on first initialization.
  Restore the original .env settings if authentication fails. For a separate
  database, select a fresh COMPOSE_PROJECT_NAME and use it for all commands.
- `make check-dev` requires free default ports and a stopped web dev server.
  It tests a disposable Compose project, including database persistence,
  conflicts, Ctrl-C, child failure and shutdown. Only its own
  test volume is removed.

## Verification and CI

From a fresh clone, run `make doctor`, `make setup`, `make check` and
`make build`. To test a running stack, start `make dev` in one terminal
and run `make smoke` then `make down` in another.

| Command | Scope |
| --- | --- |
| `make lint` | Check Ruff, ESLint and formatting |
| `make format` | Rewrite Python and frontend formatting |
| `make typecheck` | Check strict Python and TypeScript types |
| `make test` | Run pytest and Vitest |
| `make check` | Run lint, types, tests and OpenAPI drift detection |
| `make build` | Build the web app and both service images independently |
| `make smoke` | Read the running overview, probe both services and execute SELECT 1 |
| `make smoke-web` / `make smoke-services` | Start and verify the previously built targets with default ports free |
| `make check-dev` | Exercise the full development lifecycle and a real PostgreSQL outage |

The GitHub Actions job **Verify affected targets** runs on every PR. It
compares the checked-out merge with its base, counting both paths for moves.
Web and worker changes select their own builds. API changes also verify
client drift and web compatibility. Client changes verify drift and web.
Domain, provider and database changes select both Python services. Shared
HTTP runtime changes also select contract and web checks. Documentation-only
changes run setup and selector tests. Global or unknown changes and pushes to
main run everything. A failed step fails the job. Requiring that job for
merge is a separate repository setting.

See [ADR 0001](docs/adr/0001-monorepo-and-local-development.md) for the
workspace and build decisions.

## Synthetic accounts and PostgreSQL

After setup, run `make check-database` for domain tests and a disposable
PostgreSQL 17 suite. It uses random loopback ports and independent containers.
CI runs this target for API or worker changes, including financial-core and
database changes. The ordinary `make test` includes the domain tests only
for this feature.

To populate the local Compose database, use a disposable synthetic workspace.

```sh
make db-up
make db-migrate
make db-seed
make db-seed
```

The [seed](database/seed.py) inserts two owners and six accounts, each with a
balance dated 2026-01-01. It then adds a [year of history](database/history.py)
for owner 1: 254 transactions in 2025 and month-end balances for three accounts.
The history has income, spending, refunds, transfers, card payments and three
pending rows. The savings balance (account 102) is unknown on 2025-08-31.
Repeated runs preserve existing rows, including your changes to them.

The demo checking account (UUID integer 101 for owner 1) has USD 4285.50 at
2026-01-01 12:00 UTC. To find a current balance, take the latest `as_of` date on
or before the requested day, then the latest `observed_at` among the entries for
that date. A null amount means unknown, so never fall back to an older entry.
`database.balances` applies this rule. See
[ADR 0005](docs/adr/0005-manual-balance-entries.md).

**Rollback deletes data.** Run `make db-rollback` on a disposable database only.
Each run goes back one revision from the current one.

| From | Removes | Stops without changes when |
| --- | --- | --- |
| 0004 | All transactions | Any category override or transfer link is stored |
| 0003 | Institution names, archive state, notes, balance dates and request IDs | It would lose any of these, apart from request IDs, or an account uses a type added in 0003 |
| 0002 | The mapping from sign-in identities to owners | Never |
| 0001 | Balances, accounts and owners | Never |

After 0004 is rolled back, the accounts and all balance entries remain, including
the seeded month-end ones. Run `make db-migrate db-seed` to recreate the examples,
or `make db-down` to stop the local database. Logins provisioned before revision
0003 or 0004, or before rolling one of them back, need the grants in ADR 0005 or
0009 again. After rolling back 0002 or 0001, drop the logins and provision them
again as described in ADRs [0003](docs/adr/0003-local-checking.md) and
[0004](docs/adr/0004-verified-sessions.md). See
[ADR 0002](docs/adr/0002-money-and-ownership.md),
[ADR 0005](docs/adr/0005-manual-balance-entries.md) and
[ADR 0009](docs/adr/0009-ledger-storage.md) before connecting an application.
Compose credentials are for maintenance.

## Local checking demo

Use only the disposable local Compose project. After `make doctor setup`,
run these commands once for a fresh volume. The password belongs in the
ignored root .env. Skip the first line if DEMO_DB_PASSWORD is already set.

```sh
printf '\nDEMO_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
make db-up db-migrate db-demo
make dev
```

Open [Folio](http://127.0.0.1:3000). With no checking fixture the card says
**No accounts yet**. In a second terminal run `make db-seed` and reload.
Expect **Synthetic checking 101**, **$4,285.50 USD** and **Jan 1, 2026,
12:00 PM UTC**. Inspect the [API response](http://127.0.0.1:8000/v1/demo/checking)
to compare. Stop with `make down`. On subsequent starts use `make dev`.
The reader persists with the volume and `make db-demo` refuses to replace
an existing role. Keep the same password for that volume.

For an isolated test, run `.venv/bin/playwright install chromium --only-shell`
once, then `make check-demo`. On Linux add `--with-deps` if browser libraries
are missing. The test builds Next.js and runs Chromium against local servers
and a fresh PostgreSQL container. It changes the latest observation to zero
and then missing, and revokes read access to exercise an API failure.
See [ADR 0003](docs/adr/0003-local-checking.md) for isolation and rollback.
