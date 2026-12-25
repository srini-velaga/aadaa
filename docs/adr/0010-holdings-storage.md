# 0010 · Holdings storage and endpoint

Proposed for [RKI-46](https://linear.app/rkive15/issue/RKI-46). It stores the
snapshots that [0008](0008-holdings-and-allocation.md) defines, with the ownership
rules from [0002](0002-money-and-ownership.md).

## Whole snapshots, never edits

| Table | Holds |
| --- | --- |
| `securities` | An owner's securities, with a name and symbol as labels |
| `holding_snapshots` | One row per account and instant, with its cash |
| `holdings` | The positions in each snapshot |

A sold position is one that a later snapshot leaves out. Nothing is updated or
deleted, so earlier holdings stay readable and a late snapshot joins the history
without replacing a newer one. The alternative, one current row per position with a
sold date, would lose past quantities and make a replay able to reopen a position.

Save with `record_holdings`. It skips incomplete snapshots, ignores repeats and
raises `ValueError` when an instant is already stored with other contents. It takes
the owner's ledger lock from [0009](0009-ledger-storage.md), so syncs cannot
interleave. Only investment accounts can have holdings, because a debt's balance is
what is owed and would give a wrong coverage.

Securities belong to an owner, so one owner's data never reveals or renames
another's. Adapters must give a security the same ID each time. Only the newest
snapshot that holds it, in any of the owner's accounts, can change its name or symbol.

All three tables force row-level security, and every foreign key includes the owner.
The private and demo logins can only read them. The worker can add to them
([0025](0025-brokerage-holdings.md)). What was paid, a margin loan, and a security's type
and sector are stored too, but not loaded or compared yet ([0028](0028-provider-details.md)).

## The endpoint

`GET /v1/accounts/{account_id}/holdings` returns the latest snapshot and, apart from
it, the latest account value, each with its own date. It never adds them together or
fills in a missing account value from the positions.

- `holdings` is null when no complete snapshot was ever saved. That is unknown, while
  an empty list of positions means the account holds none.
- Amounts are exact. Shares and coverage are rounded to six places, so rounded shares
  may not add up to exactly 1.
- Every position is listed with a status. `unpriced` and `unsupported` ones have no
  share.
- Another owner's account and one that is not an investment both return 404.
- `GET /v1/demo/accounts/{account_id}/holdings` returns the same for the synthetic
  owner without signing in, through the read-only login.

## Rollout and rollback

Apply 0005 before deploying this code. The API refuses private requests with 503
until the new tables exist. An administrator must run this grant for logins
provisioned before 0005, and again after any downgrade and upgrade:

```sql
GRANT SELECT ON public.securities, public.holding_snapshots, public.holdings
    TO finance_private, finance_demo_reader;
```

Leave out a login that does not exist.

To roll back, stop writes, run `make db-rollback` at 0005, then revert the change and
run `make setup`. The downgrade deletes all holdings. Sources usually report only
current holdings, so export the past ones first if they matter. The seeded brokerage
account and its values stay. Its type exists only since 0003, so delete it before
rolling back 0003 itself.
