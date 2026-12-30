# 0009 · Ledger storage and the synthetic year

Proposed for [RKI-42](https://linear.app/rkive15/issue/RKI-42). It stores what
[0007](0007-cash-flow-and-transfers.md) calculates, with the ownership rules
from [0002](0002-money-and-ownership.md).

## Facts and answers are separate

| Table | Holds | Written by |
| --- | --- | --- |
| `transactions` | What the source reported | Imports and sync |
| `category_overrides` | The owner's category for a row | The owner |
| `transfer_links` | The owner's accept or reject for a pair | The owner |

[0019](0019-leaving-transactions-out.md) adds a fourth, `left_out_transactions`, and
[0044](0044-recurring-payments.md) a fifth, `not_recurring`, with the same rules. So do
[bills](0048-bill-schedules.md) with `bill_payments` and [paydays](0055-paydays.md) with
`payday_deposits` and `not_paydays`.

The private login can read the three above but can only change the last two, apart from
the rows of the owner's own CSV imports ([0014](0014-csv-imports.md)). A sync can
therefore never overwrite an answer, and an answer never edits a fact. Remove an
override to return to the provider's category. To reverse a transfer match, set
`accepted` to false. Delete the link to return to the automatic result.

All of them force row-level security, and every foreign key includes the
owner. A row uses its account's currency. Two acceptances may claim the same
row, because 0007 reports that case for review and a late row can cause it.

## Source IDs and replacements

`source_id` is the provider's ID, unique per account. `id` is ours and is what
the API, overrides and links use.

Providers give a posted charge a new ID and name the pending charge it replaces.
Pass that ID to `record_transaction` as `predecessor_source_id`. When a provider
withdraws a row, call `remove_transaction`, which keeps the row and sets
`removed_at`. Never delete a row or change these columns directly.

After each call the versions of that charge are settled together:

- A version is `current` unless its source withdrew it or a version that replaces
  it, directly or through others, still stands.
- The owner's category and transfer answers move from the other versions to the
  current one. An answer already given for the current one wins. With no current
  version, the answers wait for one to appear.

The result depends only on what the provider last said about each version. It is
the same if rows arrive in another order or are delivered again. It also covers a
posted row that is withdrawn and issued again under another ID, and a pending row
that the provider still lists after withdrawing its posted row.

This changes [0006](0006-provider-contracts.md), which said not to infer the
removal from the posted row. Waiting would show the same charge twice until the
removal arrives. The `removed` entry that follows then changes nothing visible.

We considered keeping one row and changing its source ID. A replay of the
original page would then add the pending charge a second time.

## Concurrent writes

A transfer link spans two accounts, often at two institutions. If two syncs each
replaced one side at the same time, the second could miss the link that the first
had just moved, and a pair the owner rejected would match again. So every ledger
write first takes `lock_ledger`, one lock per owner that ends with the database
transaction. The writers in `database.ledger` do this themselves, and any other
code that changes these tables must call it first. Run writers at PostgreSQL's
default isolation level, READ COMMITTED, so that they see what the previous writer
committed.

Save the owner's answers with `set_category` and `answer_transfer`. They return
false when a row is unknown, hidden or another owner's, so an old screen cannot
store an answer that nobody sees. [RKI-44](https://linear.app/rkive15/issue/RKI-44)
should return 404 for it and let the person reload. Sync workers must stage pages
before they start writing and must commit the rows with the sync checkpoint, which
[RKI-11](https://linear.app/rkive15/issue/RKI-11) adds.

`PUT /v1/transfers/{outflow_id}/{inflow_id}` saves the owner's answer about a pair
([RKI-109](https://linear.app/rkive15/issue/RKI-109)). `accepted` is `true`, `false`, or
`null` to take the answer back. It returns 409 and saves nothing for two rows that cannot
be a transfer, because [0007](0007-cash-flow-and-transfers.md) would not apply the answer.
An old answer that stopped fitting can still be taken back. The response holds every
transaction that the answer can change. Those all have the same amount, because each
possible partner of a row does, and so does each partner's rival.

A transaction lists its match, its pairs to review and every pair with an answer. That is
how the owner finds a rejected pair again, which no other list shows.

## Reading

`load_ledger` returns the current rows and every decision, as `cash_flow` needs. It
takes no lock and uses one statement, so a sync that commits meanwhile cannot split
rows from answers.

Lists must also select only `current` rows. Order them by `posted_on` and `id`, both
descending, and continue below the last pair seen. The `transactions_newest` index serves this without a sort.

The transaction endpoints from [RKI-44](https://linear.app/rkive15/issue/RKI-44)
differ in two ways. They put pending rows first, because a pending row on a later
page would otherwise appear above rows already on screen. They also load the whole
ledger for each page, because the reason that a row is left out of the totals can
depend on rows outside the page. Both reasons and totals come from `cash_flow`, so
they cannot disagree. If a ledger grows too large for this, select the page with the
index and load only the rows that 0007 needs around it.

## The synthetic year

`make db-seed` adds fixed rows for 2025 with fixed IDs. Month-end balances are
calculated backwards from the seeded accounts, so they agree with the posted rows
and end at the existing 2026-01-01 balances. The dates do not follow the clock, so
screens should open on the latest data and not on today.

Until RKI-259 the year had an unknown balance, an account without any, pending rows and a
holding without a price. Visitors took those for faults of the app, so the sample is
complete now. Tests make the gaps they need.

Its last month has something for each alert of [0043](0043-alerts.md) that needs no bank.
Seeding adds the year only where there is none, because two versions of it would add up to
neither. `make db-update-samples` replaces an older version in one transaction, with the
IDs of the rows that stay.

## Rollout and rollback

Apply 0004 before deploying this code. The API refuses private requests with 503
until the new tables exist. An administrator must run these grants for logins
provisioned before 0004, and again after any downgrade and upgrade:

```sql
GRANT SELECT ON public.transactions, public.category_overrides,
    public.transfer_links TO finance_private, finance_demo_reader;
GRANT INSERT, DELETE, UPDATE (category) ON public.category_overrides
    TO finance_private;
GRANT INSERT, DELETE, UPDATE (accepted) ON public.transfer_links
    TO finance_private;
```

Leave out a login that does not exist. The demo login is read-only and the
backend fixes its owner, as in [0003](0003-local-checking.md).

To roll back, stop writes, run `make db-rollback` at 0004, then revert the change
and run `make setup`. The downgrade deletes all transactions. It stops without
changes while any override or transfer link is stored, because those exist nowhere
else. Export or remove them first. Seeded month-end balances stay.
