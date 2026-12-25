# Personal finance platform

Use [Linear](https://linear.app/rkive15/project/personal-finance-tracker-04a6d30db7e8) for scope and [Notion](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363) for architecture.
Follow the [design guide](docs/design.md) when building or reviewing the web UI.

- Start each feature chat with the issue, mode and base revision. Default to DISCUSS. Only IMPLEMENT changes product code.
- Branch from the current default branch for each issue. Never commit or push directly to main or the current default branch. Open a PR for every change.
- Merge only after Codex completes a review of the final commit with no open findings and CI passes. Codex does not review new pushes by itself, so comment `@codex review` after the last fix. A failed, missing or usage-limited review is not clean: ask the owner. See [review and merge](CONTRIBUTING.md#review-and-merge).
- Keep changes scoped to one issue. Report checks run, failures, skipped checks and the next dependency in the PR.
- Use synthetic data only. Never commit secrets, exports or real statements. No paid operations, external deployments or live integrations without explicit approval.
- A change that stores more about a person, keeps it longer or sends it to another company also changes the [privacy policy](apps/web/app/privacy/policy.tsx). The owner approves the new text and emails everyone with an account before it starts.
- Gemini may help draft visuals and frontend components using synthetic inputs. Review accessibility, responsive behavior, missing values and types. Keep AI outside the v1 runtime.
- Start with RKI-2 (local builds), RKI-4 (money and ownership), then RKI-6 (one synthetic account). Keep database access behind the API.

## Code Review Rules

- Prioritize actionable regressions in the diff. Explain the failure case, impact and a test that reproduces it.
- Check owner isolation on every read and write. Flag private responses cached across sessions, logged credentials and real user data in fixtures.
- Check exact monetary arithmetic, currency boundaries, missing balances, debt signs and double-counted transfers.
- Verify retries and duplicate events are safe. Transaction deltas and their sync checkpoint must commit together.
- For workflow changes, check default-branch protection, permissions and whether the documented checks actually run.

## Workspace conventions

Use Make from the root. Run `make doctor` and `make setup`. Update pnpm and
uv locks with dependency changes. Validate every affected consumer.

- apps/web uses packages/api-client generated from OpenAPI. No direct database access.
- services/api and services/worker build independently. Never import one from the other.
- packages/financial-core owns domain logic and interfaces. Keep HTTP, SDKs and persistence adapters outside it.
- packages/providers owns external adapters. Keep a single migration history in database/.
- Document consequential decisions in docs/adr.

Start implementation with a failing acceptance check. Report verification gaps and rollback steps.
