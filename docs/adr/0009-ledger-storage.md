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

The private login can read all three but can only change the last two. A sync can
therefore never overwrite an answer, and an answer never edits a fact. Remove an
override to return to the provider's category. To reverse a transfer match, set
`accepted` to false. Delete the link to return to the automatic result.

All three tables force row-level security, and every foreign key includes the
owner. A row uses its account's currency. Two acceptances may claim the same
row, because 0007 reports that case for review and a late row can cause it.

## Source IDs and replacements

`source_id` is the provider's ID, unique per account. `id` is ours and is what
the API, overrides and links use.

Providers give a posted charge a new ID and name the pending charge it replaces.
Pass that ID to `record_transaction` as `predecessor_source_id`. In one database
transaction it stores the new row, hides the pending one with `removed_at` and
moves the owner's category and transfer answers. An answer already given for the
new row wins. The result is the same if the two rows arrive in the other order
or are delivered again.

We considered keeping one row and changing its source ID. A replay of the
original page would then add the pending charge a second time.

When a provider removes a row, set `removed_at` instead of deleting the row. Its
answers then survive if it returns or if its replacement arrives later.
`load_ledger` leaves out hidden rows, and lists must do the same. The caller must
run one sync at a time per account and commit the rows with the sync checkpoint,
which [RKI-11](https://linear.app/rkive15/issue/RKI-11) adds.

## Reading

`load_ledger` returns the whole ledger and every decision, as `cash_flow` needs.
For lists, order by `posted_on` and `id`, both descending, and continue below the
last pair seen. The `transactions_newest` index serves this without a sort.

## The synthetic year

`make db-seed` adds fixed rows for 2025 with fixed IDs. Month-end balances are
calculated backwards from the seeded accounts, so they agree with the posted rows
and end at the existing 2026-01-01 balances. The savings balance for 2025-08-31
is stored as unknown. Account 104 has no known balance at any time. The dates do
not follow the clock, so screens should open on the latest data and not on today.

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
