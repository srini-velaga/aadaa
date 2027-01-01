# Pull request workflow

Create a branch such as `feature/RKI-2-bootstrap` from the latest main. Push that branch, open a PR with the Linear issue and checks, and merge through GitHub only.

## Review and merge

Codex reviews every PR on GitHub, using the code review rules in [AGENTS.md](AGENTS.md). It starts when a PR opens or leaves draft. If no summary comment appears, comment `@codex review`. That one review is enough: it does not have to be repeated after its findings are fixed.

A PR that changes a money rule, sign-in or the database also gets a Claude review (`/code-review` in Claude Code) of the final commit. Say in the PR what it found.

Merge a PR only when all of these are true:

- Codex completed a review of it, or [Claude did in its place](#when-codex-is-at-its-limit).
- No finding is open, from Codex or Claude. Fix each finding, or reply on the PR with why it does not apply.
- **Verify affected targets** passed on the final commit, and the branch is up to date with main.

Squash merge, one PR at a time, because each merge leaves the other branches behind main.

Ask the owner before merging a PR that changes a money rule or the scope, weakens owner isolation or sign-in, could lose data, or needs a paid service, a deployment, credentials or a GitHub setting.

This repository continues [personal-finance-platform](https://github.com/srini-velaga/personal-finance-platform), which holds the original PRs 1 to 25. PR numbers in commit messages up to RKI-39 refer to that repository.

### When Codex is at its limit

Codex then answers that its usage limit is reached. Since 2026-12-30 the owner accepts a clean Claude review (`/code-review`) of the final commit instead, every time this happens. Say so in the PR. The other conditions stay, and Codex reviews the next PR again if it can.

Any other failed or missing review does not count as clean. Ask the owner how to proceed, and do not replace it with another review without their agreement.

## Server enforcement

The JSON in this repo does nothing until installed. An administrator can use GitHub Settings → Rules → Rulesets to import `.github/default-branch.json` if no equivalent rule exists. Alternatively, run this once from the repository root with an authenticated GitHub CLI.

```sh
gh api --method POST repos/srini-velaga/aadaa/rulesets --input .github/default-branch.json
gh api repos/srini-velaga/aadaa/rules/branches/main --jq '.[].type'
```

Confirm the active rules include pull_request, deletion and non_fast_forward. The ruleset tracks the default branch with no bypass actors. Zero required approvals lets a solo maintainer merge their own PR. Private repositories require a supported GitHub plan.

## Required check

Mark **Verify affected targets** as required. It is the last job in `.github/workflows/ci.yml` and the only check that needs requiring. It waits for the jobs that run side by side, and passes only if all of them passed:

| Job | Runs |
| --- | --- |
| Code, images and previews | Formatting, types, unit tests, API client drift, web build, `make test-previews`, service and backup images, local startup |
| Database tests | `make check-database` |
| Browser tests | `make check-demo` |

No job has path filters, so the check reports on every PR, including documentation changes. Steps that a PR does not need are skipped inside the jobs. A new job must be added to `needs` of the last one, which `tests/ci/test_workflow.py` checks.

The owner sets this in GitHub Settings → Rules → Rulesets. Edit the active ruleset for the default branch, select **Require status checks to pass**, add **Verify affected targets** and choose **GitHub Actions** as its source. `.github/default-branch.json` does not include this rule.

Also select **Require branches to be up to date before merging** when several PRs are open. CI tests a PR merged into main as it was when the run started. Without this option, a PR can merge on a result from before main moved.

## What CI selects

`scripts/affected.py` compares the PR merge commit with its first parent, which is main at the time of that merge. It never uses the base commit from the event, which goes stale when main moves. Pushes to main, changes under `tests/` and unrecognized paths run everything.

| Change | Also checks |
| --- | --- |
| `apps/web/` | Web checks and build |
| `services/worker/` | Worker image |
| `services/api/` | API image, API client drift, web checks and build |
| `packages/api-client/` | API client drift, web checks and build |
| `packages/financial-core/`, `packages/providers/`, `packages/service-runtime/`, `database/` | Both service images, API client drift, web checks and build |
| README, AGENTS, CONTRIBUTING and `docs/` | Nothing beyond setup and the path selection tests |

Some database tests run commands and SQL from `docs/`, and a pull request that changes only documentation skips them. [Run them yourself](docs/development.md#changing-the-documentation), or the next change of the code fails.

API client drift means `make check-client`: the committed TypeScript client must match the API. Tests are selected by where they live:

| Test location | Runs on changes to | Make target |
| --- | --- | --- |
| `tests/finance/test_*.py`, `tests/providers/test_*.py` | API, worker, financial-core, providers, service-runtime, database | `make check-database` |
| `postgres*.py` anywhere under `tests/` | Same as above | `make check-database` |
| Tests in those files named `browser` | Web, or the API and anything it uses | `make test-demo` |
| `tests/services/test_*.py` | API, worker and the packages they use | `make check-api`, `make check-worker` |
| `apps/web/app/**/test_*.py` | Web, or the API and anything it uses | `make test-previews` |

New files that match these patterns run without a workflow change. Give each test file a name that is unique across `tests/`, because pytest and mypy reject duplicates. For the browser targets, run `make build-web` and `.venv/bin/playwright install chromium --only-shell` first.

## Optional local check

Run in each clone after reviewing the hook. If you already use hooks, integrate the script into your existing pre-push hook instead of changing the hooks path.

```sh
chmod +x .githooks/pre-push
git config --local core.hooksPath .githooks
```

The hook checks destination refs, including deletions and multi-ref pushes. It always protects main and also checks the cached remote HEAD. After a default branch rename refresh it with `git remote set-head origin --auto`. Local checks can be skipped and do not cover web edits or API writes.
