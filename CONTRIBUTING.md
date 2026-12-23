# Pull request workflow

Create a branch such as `feature/RKI-2-bootstrap` from the latest main. Push that branch, open a PR with the Linear issue and checks, and merge through GitHub only.

## Server enforcement

The JSON in this repo does nothing until installed. An administrator can use GitHub Settings → Rules → Rulesets to import `.github/default-branch.json` if no equivalent rule exists. Alternatively, run this once from the repository root with an authenticated GitHub CLI.

```sh
gh api --method POST repos/srini-velaga/personal-finance-platform/rulesets --input .github/default-branch.json
gh api repos/srini-velaga/personal-finance-platform/rules/branches/main --jq '.[].type'
```

Confirm the active rules include pull_request, deletion and non_fast_forward. The ruleset tracks the default branch with no bypass actors. Zero required approvals lets a solo maintainer merge their own PR. Private repositories require a supported GitHub plan.

## Optional local check

Run in each clone after reviewing the hook. If you already use hooks, integrate the script into your existing pre-push hook instead of changing the hooks path.

```sh
chmod +x .githooks/pre-push
git config --local core.hooksPath .githooks
```

The hook checks destination refs, including deletions and multi-ref pushes. It always protects main and also checks the cached remote HEAD. After a default branch rename refresh it with `git remote set-head origin --auto`. Local checks can be skipped and do not cover web edits or API writes.
