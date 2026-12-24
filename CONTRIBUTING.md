# Pull request workflow

Create a branch such as `feature/RKI-2-bootstrap` from the latest main. Push that branch, open a PR with the Linear issue and checks, and merge through GitHub only.

## Server enforcement

The JSON in this repo does nothing until installed. An administrator can use GitHub Settings → Rules → Rulesets to import `.github/default-branch.json` if no equivalent rule exists. Alternatively, run this once from the repository root with an authenticated GitHub CLI.

```sh
gh api --method POST repos/srini-velaga/personal-finance-platform/rulesets --input .github/default-branch.json
gh api repos/srini-velaga/personal-finance-platform/rules/branches/main --jq '.[].type'
```

Confirm the active rules include pull_request, deletion and non_fast_forward. The ruleset tracks the default branch with no bypass actors. Zero required approvals lets a solo maintainer merge their own PR. Private repositories require a supported GitHub plan.

## Required check

Mark **Verify affected targets** as required. It is the job in `.github/workflows/ci.yml` and the only check that needs requiring. It has no path filters, so it reports on every PR, including documentation changes. Steps that a PR does not need are skipped inside the job, and any failed step fails it.

The owner sets this in GitHub Settings → Rules → Rulesets. Edit the active ruleset for the default branch, select **Require status checks to pass**, add **Verify affected targets** and choose **GitHub Actions** as its source. `.github/default-branch.json` does not include this rule.

Also select **Require branches to be up to date before merging** when several PRs are open. CI tests a PR merged into main as it was when the run started. Without this option, a PR can merge on a result from before main moved.

## What CI selects

`scripts/affected.py` compares the PR merge commit with its first parent, which is main at the time of that merge. It never uses the base commit from the event, which goes stale when main moves. Pushes to main, changes under `tests/` and unrecognized paths run everything.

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
