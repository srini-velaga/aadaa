# 0019 · Leaving a transaction out of the totals

For [RKI-76](https://linear.app/rkive15/issue/RKI-76). The owner asked to hide
transactions from the tally, such as one that looks like a glitch or belongs to someone
else. On 2026-12-24 they chose that this changes income and spending only.

## The rule

| Figure | When the owner leaves a transaction out |
| --- | --- |
| Income, spending, net and categories | Its amount no longer counts |
| Balances, net worth and holdings | No change. They come from balances, which should keep matching the bank |
| Transfer matches and every other transaction | No change |

So leaving one out changes the totals by exactly its own amount, and bringing it back
restores them. If it did not count before, such as a pending charge, nothing changes now,
and it still does not count once it posts.

## Transfers

A left-out row keeps its place in the matching from
[0007](0007-cash-flow-and-transfers.md). We considered matching as if it did not exist.
Then the other half of a transfer that the owner accepted could start to count as income
or spending, because of a choice about another row.

The cost is that a duplicate which is left out can still be a rival, so its pair stays in
the list of transfers to review until the owner answers it.

## What the owner sees

The transaction stays in the list, with the exclusion `left_out_by_owner`. That reason
wins over any other, so the owner can always see and reverse their choice. Cash flow
returns these rows with the same reason, and a warning of the same name says how many
there are in the range. `transactions_left_out` counts only the rows that the rules leave
out.

The choice is not a gap in the data. It does not make a month partial, and a month whose
only posted rows are left out has zero spending, not unknown spending.

`PUT /v1/transactions/{id}/left-out` takes `{"left_out": true}` or `false`. It returns the
updated transaction, or 404 for one that is unknown, replaced or another owner's.

## Storage

`left_out_transactions` holds one row for each transaction that is left out. It is an
answer like the ones in [0009](0009-ledger-storage.md): kept apart from what the source
reported, limited to its owner by row security and foreign keys, and written under the
ledger lock. When a posted charge replaces a pending one, or a transaction moves to
another account, the choice moves with it. Undoing an import deletes the choices about its
rows, as it does for other answers.

The demo has no such choice. It does not read the table, so a demo database can stay at an
older revision, and its login has no access.

## Rollout and rollback

Apply 0010 before deploying this code where people sign in or a sync runs. Private
requests return 503 until the table exists. An administrator must run this for logins
provisioned before 0010, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, DELETE ON public.left_out_transactions
    TO finance_private, finance_worker;
```

Leave out a login that does not exist. To roll back, stop writes, run `make db-rollback`
at 0010, then revert the change and run `make setup`. The downgrade stops without changes
while any transaction is left out, because the choice exists nowhere else.
