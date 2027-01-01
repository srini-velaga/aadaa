# Personal finance platform

Use [Linear](https://linear.app/rkive15/project/personal-finance-tracker-04a6d30db7e8) for scope and the [decision records](docs/adr/README.md) for architecture.
The [Notion page](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363) is the plan from before the first version, kept as history.
Follow the [design guide](docs/design.md) when building or reviewing the web UI.

## How to work

- One session works on one Linear ticket at a time, and each ticket gets one pull request. Create the ticket first if there is none. Clear the context (`/clear`) before the next ticket. Don't start parallel sessions or subagents unless the owner asks.
- Use Claude Opus 5.6, in the cloud. Claude builds the screens too. Codex reviews and does not build for now.
- Start each feature chat with the issue, mode and base revision. Default to DISCUSS. Only IMPLEMENT changes product code.
- Branch from the current default branch for each issue. Never commit or push directly to main or the current default branch. Open a PR for every change.
- Codex reviews each PR once, when it opens. Money rules, sign-in and database changes also get a Claude review of the final commit. Merge with no open findings and CI passing. When Codex is at its usage limit, a clean Claude review of the final commit takes its place. Any other failed or missing review is not clean: ask the owner. See [review and merge](CONTRIBUTING.md#review-and-merge).
- Keep changes scoped to one issue. Report checks run, failures, skipped checks and the next dependency in the PR.
- Use synthetic data only. Never commit secrets, exports or real statements. No paid operations, external deployments or live integrations without explicit approval.
- A change that stores more about a person, keeps it longer or sends it to another company also changes the [privacy policy](apps/web/app/privacy/policy.tsx). The owner approves the new text and emails everyone with an account before it starts.
- Gemini may help draft visuals and frontend components using synthetic inputs. Review accessibility, responsive behavior, missing values and types. Keep AI outside the v1 runtime.
- Keep database access behind the API.
- A rule that the next session needs goes into a guide or decision record in the same PR. Notes outside the repository hold only the owner's decisions, what is live and what is open.

## Easy to get wrong

- This repository is public. Never describe a security gap that is still open in a commit, branch or PR. Write it in Linear. Keep what providers charge this project out too.
- A merge to main updates the demo website at once. The demo's API and database change only after the owner approves the run on GitHub. A website change must work with the deployed API, or wait for the new one.
- The private environment updates only by hand. Read [updating it](docs/private-environment.md#updating-it) first.
- A PR title with a ticket number closes that ticket in Linear on merge, and Linear closes a parent when its last sub-issue is done. Check the parent's own criteria. Never delete a ticket.
- Keep README.md to the steps that run the app. Other detail goes in [docs/development.md](docs/development.md).

## Read before changing

| What | Read |
| --- | --- |
| A figure, a money rule or a forecast | [Decision records](docs/adr/README.md) |
| Tables, migrations or the ledger | [Changing the database](docs/development.md#changing-the-database) |
| API endpoints, logging or the worker | [Changing the API](docs/development.md#changing-the-api) |
| Web pages | [Changing the web app](docs/development.md#changing-the-web-app), [design guide](docs/design.md) |
| Tests | [Writing database and browser tests](docs/development.md#writing-database-and-browser-tests) |
| A guide or decision record | [Changing the documentation](docs/development.md#changing-the-documentation) |
| Hosted services | [Deployment](docs/deployment.md), [private environment](docs/private-environment.md) |

## Code Review Rules

- Prioritize actionable regressions in the diff. Explain the failure case, impact and a test that reproduces it.
- Check owner isolation on every read and write. Flag private responses cached across sessions, logged credentials and real user data in fixtures.
- Check exact monetary arithmetic, currency boundaries, missing balances, debt signs and double-counted transfers.
- Verify retries and duplicate events are safe. Transaction deltas and their sync checkpoint must commit together.
- Flag a regular expression over text from people, files or banks that does not run in linear time.
- For workflow changes, check default-branch protection, permissions and whether the documented checks actually run.

## Workspace conventions

Use Make from the root. Run `make doctor` and `make setup`. Update pnpm and
uv locks with dependency changes. Validate every affected consumer.

- apps/web uses packages/api-client generated from OpenAPI. No direct database access.
- services/api and services/worker build independently. Never import one from the other.
- packages/financial-core owns domain logic and interfaces. Keep HTTP, SDKs and persistence adapters outside it.
- packages/providers owns external adapters.
- packages/service-runtime owns what both services share: health checks, database probes and logs.
- Keep a single migration history in database/.
- Document consequential decisions in docs/adr.

Start implementation with a failing acceptance check. Report verification gaps and rollback steps.
