# Decision records

Each record says what was decided, why, and what was left out. All of them describe something
that is merged. “Proposed for” or “Accepted for” only names the ticket that a record was written
for. The code and its tests say what happens today, so correct a record that differs from them.

The [Notion page](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363) is the plan from
before the first version. Where a record differs from it, the record is newer.

## Which one to read

| About | Records |
| --- | --- |
| Money, balances and net worth | [0002](0002-money-and-ownership.md) amounts and owners, [0005](0005-manual-balance-entries.md) typed-in balances, [0011](0011-overview-and-coverage.md) totals and gaps, [0017](0017-balance-snapshots.md) balances from banks, [0038](0038-estimated-net-worth.md) estimated days |
| What counts as income and spending | [0007](0007-cash-flow-and-transfers.md) the main rule and transfers, [0019](0019-leaving-transactions-out.md) left out by the owner, [0042](0042-unlinked-cards.md) cards that aren’t linked |
| Categories | [0037](0037-keyword-rules.md) rules, after [0030](0030-category-rules.md), [0039](0039-own-categories.md) added by people, [0040](0040-automatic-labels.md) our own labels, [0049](0049-several-categories-at-once.md) several at once |
| Looking back at spending | [0041](0041-cash-flow-breakdown.md) by category and vendor, [0043](0043-alerts.md) alerts and the usual month, [0051](0051-spending-pace.md) usual pace, [0052](0052-monthly-review.md) monthly review, [0053](0053-what-changed.md) what changed, [0059](0059-watches.md) watches |
| Recurring payments and forecasts | [0044](0044-recurring-payments.md) found by a rule, [0048](0048-bill-schedules.md) set by the owner, [0045](0045-looking-ahead.md) next month |
| Optional planning | [0055](0055-paydays.md) paydays, [0056](0056-cash-ahead.md) next 30 days, [0057](0057-savings-goals.md) savings goals, [0058](0058-monthly-plan.md) monthly plan |
| Investments and cards | [0008](0008-holdings-and-allocation.md) allocation, [0061](0061-all-investments.md) all accounts together, [0010](0010-holdings-storage.md) storage, [0025](0025-brokerage-holdings.md) from brokerages, [0046](0046-card-list.md) the list of cards, [0047](0047-card-rewards.md) rewards |
| The ledger and files | [0062](0062-account-nicknames.md) account nicknames, [0009](0009-ledger-storage.md) storage, [0014](0014-csv-imports.md) CSV imports and limits, [0034](0034-typed-in-accounts-at-a-bank.md) a bank’s account that was typed in before |
| Banks | [0006](0006-provider-contracts.md) contracts, [0013](0013-plaid-mapping.md) Plaid’s answers, [0016](0016-transaction-sync.md) sync, [0018](0018-bank-events-and-jobs.md) jobs and the worker, [0021](0021-linking-a-bank.md) linking and tokens, [0028](0028-provider-details.md) stored details, [0029](0029-free-bank-links.md) free links |
| Sign-in and the browser | [0004](0004-verified-sessions.md) sessions, [0015](0015-browser-sign-in.md) the pages, [0020](0020-authenticator-setup.md) authenticators, [0036](0036-passkeys.md) passkeys, [0060](0060-robot-check.md) robot check, [0035](0035-content-security-policy.md) content policy |
| A person’s data | [0022](0022-export-and-deletion.md) export and deletion, [0031](0031-activity-log.md) activity log, [0032](0032-usage.md) page openings, [0033](0033-costs.md) costs |
| Running it | [0001](0001-monorepo-and-local-development.md) repository, [0003](0003-local-checking.md) local demo, [0012](0012-hosting.md) hosting, [0023](0023-private-environment.md) private environment, [0024](0024-backups.md) backups, [0027](0027-failure-alerts.md) failure alerts, [0054](0054-publishing-the-demo.md) publishing the demo |

## Changed by a later one

| Record | Changed by | What |
| --- | --- | --- |
| [0006](0006-provider-contracts.md) | [0009](0009-ledger-storage.md) | A pending charge is hidden as soon as the posted one names it |
| [0007](0007-cash-flow-and-transfers.md) | [0042](0042-unlinked-cards.md) | Payments to a card that isn’t linked can count as spending |
| [0012](0012-hosting.md) | [0054](0054-publishing-the-demo.md) | GitHub publishes the demo’s API after the owner approves |
| [0015](0015-browser-sign-in.md) | [0036](0036-passkeys.md), [0060](0060-robot-check.md) | Passkeys, and a robot check before the sign-in |
| [0030](0030-category-rules.md) | [0037](0037-keyword-rules.md) | Rules are for a keyword, no longer for one merchant only |
| [0044](0044-recurring-payments.md) | [0048](0048-bill-schedules.md) | A schedule that the owner sets comes before the automatic rule |

## Adding one

- Take the next free number. 0026 and 0050 were never used, so don’t fill them.
- When it changes an earlier record, add a line to that one with a link, and a row above. Leave
  its reasons as they are.
- A change of a money rule needs the owner’s decision first. Write down the day.
- A new table needs the parts under
  [Changing the database](../development.md#changing-the-database), and
  [the privacy policy](../../apps/web/app/privacy/policy.tsx) if it stores more about a person.
