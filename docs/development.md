# Development guide

Start with the [README](../README.md) to get the app running. This page covers
the rest: other ways to install the tools, every command, tests, the database and
the API client. Use synthetic data only. No cloud account or provider credentials
are needed.

## Installing the tools

You need a POSIX shell, GNU Make and these exact versions. `make doctor` checks
them, plus the Docker engine and Compose plugin.

| Tool | Version | Pinned in |
| --- | --- | --- |
| Node | 24.24.0 | `.node-version` |
| pnpm | 11.25.0 | `package.json` |
| uv | 0.9.28 | `scripts/doctor.sh` |
| Python | 3.14, any patch | `.python-version` |

Any Node version manager works. On Linux, install
[fnm](https://github.com/Schniz/fnm#installation) and
[Docker Engine with Compose](https://docs.docker.com/engine/install/), then
follow the README from the uv step.

To use Colima instead of Docker Desktop, run
`brew install colima docker docker-compose`, make the Compose plugin discoverable
as `brew info docker-compose` describes, and run `colima start`. Check
`docker info` and `docker compose version`.

`make setup` installs both locked workspaces and creates `.env` if it is missing.
It works without Docker and never overwrites your `.env`.

## Running the app

`make dev` starts PostgreSQL 17 on 127.0.0.1:5432, waits up to 30 seconds for it
to be healthy, then starts the web app, API and worker on loopback.

| Address | What it is |
| --- | --- |
| http://127.0.0.1:3000 | Web app |
| http://127.0.0.1:8000/readyz | API readiness |
| http://127.0.0.1:8001/readyz | Worker readiness |
| http://127.0.0.1:8000/v1/demo/overview | Demo net worth, change and history |

| Command | Effect |
| --- | --- |
| `make dev` | Run all three apps in the foreground with PostgreSQL |
| `make dev-web` | Run Next.js alone with hot reload |
| `make dev-api` / `make dev-worker` | Run one Python service. Restart after Python edits |
| `make db-up` / `make db-down` | Start or stop the database independently |
| `make down` | Stop supervised apps and Compose in this project, preserving the volume |

Ctrl-C stops the foreground group. If a child exits, its siblings stop too. A
database already running before `make dev` stays running in either case. For
separate terminals, start with `make db-up` and run each app individually. Use
`make down` from the same checkout with the same Compose project name.

`GET /healthz` returns 200 independently of PostgreSQL, and so does `GET /health`,
which also works from outside Cloud Run. `GET /readyz`, or `/ready` on Cloud Run, runs
`SELECT 1` with a two-second timeout and returns 503 on database failure. It asks the
database at most every five seconds, and never without `POSTGRES_PASSWORD`. Both are
operational checks outside the /v1 business API. The web app doesn't show them.

### Settings

Settings live in `.env`. Shell values take precedence, for example
`WEB_PORT=3100 make dev`. Use distinct free ports for WEB_PORT, API_PORT,
WORKER_PORT and POSTGRES_PORT.

Database commands use 127.0.0.1 unless `POSTGRES_HOST` is set. A remote host also
needs `PGSSLMODE=verify-full`. See the [deployment guide](deployment.md).

Only the API receives `PRIVATE_DB_*` and `DEMO_DB_*` settings, only the worker receives
`WORKER_DB_*`, and both receive `PLAID_*` and `BANK_TOKEN_KEYS`, or `BANK_TOKEN_KMS_KEY`
when hosted. Keep these credentials out of the web application's environment files. Set
API_BASE_URL in the web server's environment to override http://127.0.0.1:8000.

Sign-in is off by default. To try it against a local Supabase Auth server, set
SUPABASE_ISSUER to `http://127.0.0.1:54321/auth/v1` and SUPABASE_PUBLISHABLE_KEY for the
web server. The API accepts tokens only from a supabase.co project, so
`tests/finance/postgres_sign_in_browser.py` runs the whole flow with a pretend server.
See [ADR 0015](adr/0015-browser-sign-in.md).

### Plaid's Sandbox

Tests use a stand-in for Plaid, so no account is needed. To check the code against
Plaid's free Sandbox and its pretend banks, create `.env.plaid`:

```sh
PLAID_ENV=sandbox
PLAID_CLIENT_ID=
PLAID_SECRET=
```

Fill in the client ID and the **Sandbox** secret from
[Plaid's dashboard](https://dashboard.plaid.com/developers/keys). Git ignores the file.
Then run `make check-plaid-sandbox` with Docker running. It uses its own database, never
prints a key or token, and removes the pretend connections at the end. It covers a bank and a
brokerage, but not Plaid's sign-in window or webhooks. `make check-database` runs the same
steps against a stand-in, which finds mistakes in the check before anyone needs keys. See
[ADR 0021](adr/0021-linking-a-bank.md) and [ADR 0025](adr/0025-brokerage-holdings.md).

### The web app without Python or a database

Run `pnpm install --frozen-lockfile` and `make build-web`, then
`pnpm --filter @finance/web start --hostname 127.0.0.1`. The build uses the
committed TypeScript client. Without the API, the overview shows
**Net worth could not be loaded.**

## Database

| Command | Effect |
| --- | --- |
| `make db-migrate` | Upgrade to the latest revision |
| `make db-seed` | Add the synthetic examples. Repeated runs preserve existing rows |
| `make db-rename-samples` | Give rows from an older seed their readable names. It leaves names you changed alone |
| `make db-update-samples` | Replace an older sample year with the current one. Safe to repeat |
| `make db-demo` | Create the read-only login that the overview uses |
| `make db-worker` | Create the logins of the private sync worker and the webhook receiver. See [ADR 0018](adr/0018-bank-events-and-jobs.md) |
| `make db-private`, `make db-invite`, `make check-private` | Set up, open and check the hosted [private environment](private-environment.md) |
| `make check-bank-updates` | Try the hosted [bank updates](bank-updates.md) with pretend banks. Only for a version from before real ones |
| `make try-devices` | Show sign-in codes for a test user on real devices. Only for such a version too |
| `make db-expire-imports` | Delete uploaded CSV files that nobody confirmed within 24 hours. See [ADR 0014](adr/0014-csv-imports.md) |
| `make activity OWNER=ID` | Print what one person changed, in order. See [ADR 0031](adr/0031-activity-log.md) |
| `make db-usage`, `make usage` | Set up and print how many people use what. See [ADR 0032](adr/0032-usage.md) |
| `make costs` | Print what each person costs a month. See [ADR 0033](adr/0033-costs.md) |
| `make db-after-restore` | After restoring a backup, repeat the deletions and disconnects that it undid. See [ADR 0022](adr/0022-export-and-deletion.md) |
| `make backup-key`, `make db-backup`, `make db-restore`, `make db-reconnect` | Set up and restore the encrypted [backups](backups.md) of the private environment |
| `make db-rollback` | Go back one revision. **This can delete data** |

The [seed](../database/seed.py) inserts two owners and six accounts, each with a
balance dated 2026-01-01. The demo checking account (UUID integer 101 for owner 1)
has USD 4285.50. It then adds a [year of history](../database/history.py) for
owner 1: 354 transactions in 2025 and the balances of four accounts. Nothing is
unknown, pending or waiting for an answer, so every month is complete. December has
something for each alert that needs no bank. Repeated runs also
keep your changes to existing rows, and an older sample year as it is. Replace that one with
`make db-update-samples`. It stops without changes if you gave a transaction that goes
another category.

Last, it adds a [brokerage account](../database/portfolio.py) (UUID integer 105) for
owner 1 with month-end holdings and values, all with a price.

A test of partial figures takes the sample apart first, with
[`incomplete_sample.py`](../tests/finance/incomplete_sample.py).

The demo's credit card has a [made-up product](../database/sample_card.py) with rates and an
annual fee. It is part of the code, so no command has to store it.

To find a current balance, take the latest `as_of` date on or before the requested
day, then the latest `observed_at` among the entries for that date. A null amount
means unknown, so never fall back to an older entry. `database.balances` applies
this rule. See [ADR 0005](adr/0005-manual-balance-entries.md).

`make db-demo` needs DEMO_DB_PASSWORD in `.env` and refuses to replace an existing
login, so keep the same password for as long as you keep the database. See
[ADR 0003](adr/0003-local-checking.md) for isolation and how to remove the demo.

Compose credentials are for maintenance. Read
[ADR 0002](adr/0002-money-and-ownership.md) before connecting an application.

### Rolling back

Run `make db-rollback` on a disposable database only. Each run goes back one
revision from the current one.

| From | Removes | Stops without changes when |
| --- | --- | --- |
| 0037 | Optional account nicknames. The original account names stay | Any nickname is set |
| 0036 | What people watch, with its names and targets. The transactions stay | Anything is watched |
| 0035 | That people turned the monthly plan on. Paydays, bills and goals stay | Any plan is on |
| 0034 | The savings goals and their progress. Transactions stay | Any goal is stored |
| 0033 | The payments and transfers people plan | Any is stored |
| 0032 | The paydays people set up or dismissed. The deposits stay | Any payday or dismissal is stored |
| 0031 | The bills whose schedule people set. The payments stay | Any schedule is stored |
| 0030 | Which cards people picked, and the rates they added. The list of cards stays | Any card is picked |
| 0029 | The list of credit cards. The worker fetches it again, but not what a rate was before it changed | Never |
| 0028 | Which payments people said are not recurring. The payments stay | Any such choice is stored |
| 0027 | Which alerts people have read, so those show again | Never |
| 0026 | Which cards aren't linked, so that payments to them count as spending. The payments stay | Any such answer is stored |
| 0025 | The four categories for what arrives without one | Any of them is stored |
| 0024 | The categories that owners can add | Any own category is stored |
| 0023 | That a category rule can look for a keyword. Rules for a merchant stay | Any rule for a keyword is stored |
| 0022 | Which passkeys people allowed, so they have to add them again. The codes still work | Never |
| 0021 | The saved costs of past months, and what deleted accounts cost | Never |
| 0020 | Which pages people opened, their totals, and which accounts are our own | Never |
| 0019 | The whole activity log. What the actions changed stays | Never |
| 0018 | Which category the owner always wants for a merchant. Transactions and their own categories stay | Any rule is stored |
| 0017 | Bank links that were given to people on top of the free ones. Linked banks stay | Never |
| 0016 | Details that nothing shows yet, such as credit limits, what was paid for a holding, and merchant IDs. Balances, transactions and holdings stay | Never |
| 0015 | Which questions about possible copies were answered. The answers stay as they are | Never |
| 0014 | Open questions about accounts that may be copies, and which IDs an account had before. Those accounts stay out of the totals | Never |
| 0013 | How the last holdings update of each connection went. Holdings stay | Never |
| 0012 | When consent was withdrawn, confirmed actions and the record of deletions | A bank is still disconnecting, or any deletion is recorded |
| 0011 | Bank names, consents, sealed bank tokens and the jobs that owners started | Any token or consent is stored |
| 0010 | Which transactions the owner left out of their totals. The transactions stay | Any is left out |
| 0009 | The record of refresh jobs and their outbox. Due connections are found again | Never |
| 0008 | Source times of balances from providers, and the state of each connection. Balances stay | Never |
| 0007 | Provider connections, their account links, sync cursors and gaps | Any connection is stored |
| 0006 | Uploaded CSV files that wait for confirmation. Transactions stay | Any confirmed import is stored, even an undone one |
| 0005 | All holdings, past ones included, and securities. Accounts and balances stay | Never |
| 0004 | All transactions. Accounts and balances stay | Any category override or transfer link is stored |
| 0003 | Institution names, archive state, notes, balance dates and request IDs | It would lose any of these, apart from request IDs, or an account uses a type added in 0003, as the seeded brokerage account does |
| 0002 | The mapping from sign-in identities to owners | Never |
| 0001 | Balances, accounts and owners | Never |

Run `make db-migrate db-seed` to recreate the examples.

Logins created before one of these revisions, or before rolling it back, need its
grants again: [ADR 0005](adr/0005-manual-balance-entries.md) for 0003 (private login
only), [ADR 0009](adr/0009-ledger-storage.md) for 0004,
[ADR 0010](adr/0010-holdings-storage.md) for 0005,
[ADR 0014](adr/0014-csv-imports.md) for 0006 (private login only),
[ADR 0017](adr/0017-balance-snapshots.md) for 0008 (private login only),
[ADR 0018](adr/0018-bank-events-and-jobs.md) for 0009 (worker and receiver logins),
[ADR 0019](adr/0019-leaving-transactions-out.md) for 0010 (private and worker logins),
and [ADR 0021](adr/0021-linking-a-bank.md) for 0011 and 0014 (private and
worker logins). For 0012 and 0015, create the logins again as described in
[ADR 0022](adr/0022-export-and-deletion.md).
[ADR 0025](adr/0025-brokerage-holdings.md) has those for 0013, and
[ADR 0028](adr/0028-provider-details.md) those for 0016 (both private and worker logins).
[ADR 0029](adr/0029-free-bank-links.md) has the one for 0017 (private login only).
[ADR 0030](adr/0030-category-rules.md) has those for 0018,
[ADR 0031](adr/0031-activity-log.md) those for 0019, and
[ADR 0032](adr/0032-usage.md) those for 0020 (all for the private and worker logins).
[ADR 0033](adr/0033-costs.md) has those for 0021 (worker login, and the one for the numbers), and
[ADR 0036](adr/0036-passkeys.md#rollout) those for 0022 (private and worker logins).
[ADR 0037](adr/0037-keyword-rules.md#rollout) has the one for 0023 (private login only), and
[ADR 0039](adr/0039-own-categories.md#rollout) those for 0024 (private and worker logins).
[ADR 0046](adr/0046-card-list.md#rollout) has those for 0029 (worker login only), and
[ADR 0047](adr/0047-card-rewards.md#rollout) those for 0030 (private and worker logins).
[ADR 0048](adr/0048-bill-schedules.md#rollout) has those for 0031 (private and worker logins), and
[ADR 0055](adr/0055-paydays.md#rollout) those for 0032 (private and worker logins).
[ADR 0056](adr/0056-cash-ahead.md#rollout) has those for 0033 (private and worker logins), and
[ADR 0057](adr/0057-savings-goals.md#rollout) those for 0034 (private and worker logins).
[ADR 0058](adr/0058-monthly-plan.md#rollout) has those for 0035 (private and worker logins), and
[ADR 0059](adr/0059-watches.md#rollout) those for 0036 (private and worker logins).
[ADR 0062](adr/0062-account-nicknames.md#rollout) has the grant for 0037 (private login only). After
rolling back 0002 or 0001, drop the logins and create them again as described in ADRs
[0003](adr/0003-local-checking.md) and [0004](adr/0004-verified-sessions.md).

### Changing the database

**Migrations**

- Keep one open migration at a time, so two branches don't take the same revision or
  ADR number.
- Add the new revision to the table under [Rolling back](#rolling-back), and list the
  ADR that has its grants below the table.
- If a hosted environment needs new grants, add the ADR to `UPDATES` in
  `tests/finance/postgres_provider_details.py`. Add the table's grant to the test logins
  in `tests/finance/postgres.py`.
- Each new version of the API migrates the demo's database before visitors get it. So a
  migration must leave the version before it working, also for the private environment:
  add first, and remove in a later release. Name the columns in shared queries, and never
  select every column of `transactions`. The [deployment](deployment.md#updates) tries both
  versions.
- The demo's login keeps the rights it got at revision 0005. Code behind `/v1/demo` can't
  read a newer table. `tests/finance/postgres_hosted.py` checks this. A demo address with a
  new required value also needs a line in `scripts/check_demo.py`.

**New tables**

- A table with an `owner_id` goes into `database/export.py` (exported, or left out with
  a reason), into `ERASABLE` in `database/provision_worker.py` and into `fill()` in
  `tests/finance/postgres_privacy.py`.
- Add its row security to the check in `database/private.py`.
- A table that holds an owner's answers about transactions also belongs in
  `_move_answers` and `load_ledger` in `database/ledger.py`, in undoing an import
  (`database/imports.py`) and in the provision scripts. The demo must not read it.

**The ledger**

- Change transactions through `database/ledger.py`, never with a direct update.
- A new total made from transactions loads them with `load_ledger_and_gaps` and passes
  the gaps on, so it can say that it is partial. The demo reads no gaps.
- Whatever starts to count as spending also goes into `CashFlow.spent`, or the breakdown
  no longer adds up.
- A new join on `provider_accounts` leaves out retired IDs.
- Take locks in this order: ledger, connection, consent. Any other order can deadlock.

**Sample data**

Row IDs in `database/history.py` are made from the text `Synthetic <merchant>`, so don't
change that text. To show another name, add it to `MERCHANTS`. `make db-update-samples`
brings a seeded database up to date. The homepage's [excerpts](design.md#homepage) and the
[case study's screenshots](case-study.md) follow the sample data of the live demo.

### Start again with an empty database

The database lives in a Docker volume that keeps the credentials from its first
start. If they no longer match `.env`, either restore the original `.env` or start
again. **This deletes everything in the local database**, including for any other
clone that uses the same Compose project name.

```sh
make down
docker compose --env-file .env -f infrastructure/compose.yaml down --volumes
make db-up db-migrate db-demo db-seed
```

To keep the old database and use a separate one, set a new COMPOSE_PROJECT_NAME in
`.env` instead.

If the database does not start, check
`docker compose --env-file .env -f infrastructure/compose.yaml logs db`.

## Tests and checks

From a fresh clone, run `make doctor`, `make setup`, `make check` and `make build`.
To test a running stack, start `make dev` in one terminal and run `make smoke` then
`make down` in another.

| Command | Scope |
| --- | --- |
| `make lint` | Check Ruff, ESLint and formatting |
| `make format` | Rewrite Python and frontend formatting |
| `make typecheck` | Check strict Python and TypeScript types |
| `make test` | Run pytest and Vitest |
| `make check` | Run lint, types, tests and OpenAPI drift detection |
| `make check-web` | Run ESLint, formatting, types and Vitest for the web app |
| `make check-api` / `make check-worker` | Run Ruff, strict mypy, health tests and import boundaries for one service |
| `make check-database` | Run domain tests and a disposable PostgreSQL 17 suite on random loopback ports |
| `make check-plaid-sandbox` | Link a pretend bank in [Plaid's Sandbox](#plaids-sandbox). Needs keys, so CI does not run it |
| `make build` | Build the web app, both service images and the backup image independently |
| `make build-web` / `make build-api` / `make build-worker` / `make build-backup` | Build one of them |
| `make smoke` | Read the running overview, probe both services and execute SELECT 1 |
| `make smoke-web` / `make smoke-services` | Start and verify the previously built targets with default ports free |
| `make check-dev` | Exercise the full development lifecycle and a real PostgreSQL outage |
| `make check-demo` | Build the web app, then run `make test-demo` |
| `make test-demo` | Run the browser tests that use a database, in Chromium. Needs `make build-web` |
| `make test-previews` | Run the browser tests beside the web code. Needs `make build-web` |

- `make smoke-services` checks package isolation and tests database loss and
  recovery with its own PostgreSQL container.
- `make check-dev` needs free default ports and a stopped web dev server. It uses
  its own Compose project and removes only its own test volume.
- `make check-database` and `make test-previews` run four tests at a time. Each test must
  start its own container or server on a free port. Add `PARALLEL=` to run one at a time.
- Browser tests need `.venv/bin/playwright install chromium --only-shell` once. On
  Linux add `--with-deps` if browser libraries are missing.

[Contributing](../CONTRIBUTING.md#what-ci-selects) explains which checks CI runs.

### Writing database and browser tests

- Run the `postgres*.py` tests with `make check-database`. If one pytest command names
  `tests/finance` and also those files, they are left out and the run still passes.
- The demo's browser tests run one at a time. Don't run a browser while containers start
  or stop: Chromium then drops open requests.
- Wait with `wait_until` from `tests/finance/postgres.py`. Playwright's
  `wait_for_function` uses `eval`, which our pages refuse.
- Don't lose a response with `page.route(..., times=1)`, because the page repeats the
  request while Playwright removes the route. Hold the routes and continue the second.
- On a signed-in Overview, wait for `networkidle` before you pick a month.
- With the pretend sign-in, leave 1.1 seconds between two codes. Install Playwright's
  fake clock before the page opens, or the time of 1970 signs the test out.
- A test that searches stored text for digits leaves out times and random IDs, which
  match by chance.

### In a cloud container

A Claude Code container has Docker, Node and Chromium, but Docker is off and the versions
differ from ours. With the container's own Node, tests of the sign-in session fail. Run this
from the root, in the shell that runs the tests:

```sh
node="v$(cat .node-version)"
mkdir -p ~/node ~/browsers
curl -fsSL "https://nodejs.org/dist/$node/node-$node-linux-x64.tar.xz" \
  | tar -xJ -C ~/node --strip-components=1
export PATH="$HOME/node/bin:$PATH" PLAYWRIGHT_BROWSERS_PATH="$HOME/browsers"
make setup
shell=$(.venv/bin/playwright install --dry-run chromium --only-shell \
  | grep -o 'chromium_headless_shell-[0-9]*' | head -1)
ln -sfn /opt/pw-browsers/chromium_headless_shell-[0-9]* ~/browsers/"$shell"
nohup dockerd > /tmp/dockerd.log 2>&1 &
```

The link lets Playwright use the installed Chromium, which is a little older than the pinned
one. CI tests with the pinned one. Docker stops when the container pauses. If it doesn't start
again, delete `/var/run/docker.pid` first.

### Updating dependencies

Dependabot opens one pull request a month for each group: base images, Python packages,
web packages, the Vercel tool that publishes the private website and GitHub's actions.
Review and check it like any change, and don't merge it only because it is green. An
image or Python package reaches the hosted services when they are deployed again. A new
major version of a package is left for us to plan, except one of the Vercel tool.

The images pin Python by version and digest, so a rebuild gives the same system. Locally
and in CI any Python 3.14 works. uv is pinned in several places that have to agree, so
Dependabot leaves it alone.

## API client

Keep web data access behind `@finance/api-client`. After a Python contract change,
run `make setup`, then `make generate-client`, and commit the updated
`packages/api-client/index.ts`. `make check-client` compares it with the in-memory
FastAPI schema without writing files or starting services.

## Changing the API

- Every endpoint that is not a `GET` records what changed in the
  [activity log](adr/0031-activity-log.md), or is named there with a reason.
- A 422 answer never repeats a submitted value, so keep values out of validator
  messages. Use number types that refuse `NaN` and `Infinity`. A new path parameter or
  body type also needs `body_fields()` in `tests/services/test_api_errors.py`.
- Demo routes take `DemoAccess` from `finance_api/demo.py`.
- A regular expression over text from people, files or banks must run in linear time, also in
  the packages and the web app. Python and JavaScript try again from every place where a
  pattern can start, so avoid nested repeats and a `.*` after a word that can occur many
  times. Limit how long the text can be, and test with a long one that almost matches.
- Never log an error's text. Use `service_runtime.logs.describe(error)`. An `ERROR` line
  of a hosted service emails the owner, so log expected trouble as `INFO` or `WARNING`.
- Keep amounts, names, emails, addresses, keywords and session IDs out of logs and out
  of request addresses. That is why a keyword preview is a `POST`.
- The worker asks Plaid for holdings only after the owner agreed, because the first
  request starts a monthly charge ([ADR 0025](adr/0025-brokerage-holdings.md)).

## Changing the web app

- Pages under `app/(shell)` don't render a `main` landmark, because the shell owns it.
- A private page uses `useSession` and `session.call` from `app/session`, shows
  `SessionStatus` while the sign-in flow isn't known, and keys its view by the session
  ID. Load data with `readPrivate` and `useFirstLoad`. A request started while rendering
  or in a `useState` initializer is sent many times.
- Filters of a signed-in page never go into the address.
- The demo must not receive the bank code. Pages it shares import
  `accounts/bank-state.ts`, never `accounts/banks.ts`, and load the signed-in part with
  `lazy()`.
- A new outside host goes into `content-security-policy.ts`, and a script of ours needs
  the nonce. Pages under `/preview` call `hideOnVercel()` themselves, because a crafted
  request can skip a layout.
- A new page behind the sign-in also needs its name in `Page`
  (`financial_core/activity.py`) and in `app/session/page-name.ts`.
- The `/api/private` proxy ends a request after 10 seconds. A slow download goes into
  `FILES` in its route, which allows 30.
- Don't add a `loading.tsx` beside the import page: the demo would answer 200, not 404.
- Requests that are repeated after a while come back one by one. Show only figures of the
  same reading together, with `of`, `last` and `behind` from `useAnswers`
  (`components/cash-flow-view/requests.tsx`).
- After a wait, move the focus only if `wentOnFrom` (`components/focus.ts`) says no.
- In charts, keep `axisTick.interval: 0`, or the shading of a gap lands on the wrong
  days. Send unknown periods at the start or end of a range as `null`, because a chart
  only sees gaps between the first and last period it gets.

## Code boundaries

| Path | Holds |
| --- | --- |
| `apps/web` | The website. It reads data only through `packages/api-client` |
| `services/api`, `services/worker` | The two services. They never import each other |
| `packages/financial-core` | Every money rule, with the standard library only |
| `packages/providers` | Plaid, CSV files, the card list and the pretend bank |
| `packages/service-runtime` | Health checks, database probes and logs of both services |
| `database` | Tables, migrations, queries, sample data and the commands above |
| `infrastructure`, `scripts` | Images and deployment, and the checks of hosted environments |
| `tests` | Tests across the parts. Those of one web page are beside its code |

See [ADR 0001](adr/0001-monorepo-and-local-development.md) for the workspace and build
decisions.

## Changing the documentation

- A guide says how things are now. Why they are so goes into a
  [decision record](adr/README.md).
- Some tests run the commands and SQL in `docs/`, and CI skips them when a pull request
  changes nothing else. `grep -rlF NAME_OF_THE_FILE tests` lists them. Run those with
  Docker, such as
  `.venv/bin/python -m pytest -n 4 tests/finance/postgres_provider_details.py`.
- Search for a heading's anchor before you rename it. No check finds a broken link.
- When the demo changes, follow the walkthrough of the [case study](case-study.md) again.
