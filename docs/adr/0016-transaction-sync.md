# 0016 · Transaction sync and its checkpoint

Proposed for [RKI-11](https://linear.app/rkive15/issue/RKI-11). It puts the sync rules
from [0006](0006-provider-contracts.md) into practice, on the ledger from
[0009](0009-ledger-storage.md). `finance_worker.sync` fetches and `database.sync`
stores. The worker calls both ([0018](0018-bank-events-and-jobs.md)).

## One sync

1. Read the saved cursor and close the database transaction.
2. Fetch every page into memory.
3. In one database transaction, move the cursor and apply the pages in order.

We do not reduce the pages to one net result first. That lost the owner's answers when a
row changed more than once, for example when it moved, posted and was removed.

An error at any point leaves the rows and the cursor as they were, so a sync is always
safe to repeat. If the data changes between two pages, all pages are dropped and the
sync starts again from the saved cursor. It gives up after three attempts.

A row that the database refuses, such as one with an ID over 255 characters, breaks the
provider contract. It fails every sync of its connection until the adapter is corrected,
because skipping it could hide a loss.

## One writer for each connection

The commit takes the owner's ledger lock and moves the cursor only if it is still the
one that this sync started from. If another sync committed first, the pages may be older
than what is stored, so they are dropped and the sync starts again from the newer cursor.

We considered holding a lock for the whole sync. That would keep a database transaction
open during slow provider calls, and Supabase's transaction pooler does not support
session locks. The cost of our choice is that overlapping syncs may fetch the same pages twice.

The commit holds the owner's ledger lock, so their own edits wait for it. It therefore
writes 1,000 rows at a time, in `apply_changes`. What is stored for a charge depends only
on what the provider last said about each of its versions, so the outcome is worked out in
memory first. The owner's answers move from version to version in order, so a charge goes
one change at a time when an answer may move, as when a pending charge that they
categorized posts. That takes about 17 statements.

| Transactions in a first sync | One at a time | In batches |
| --- | --- | --- |
| 250 | 1,006 statements, 0.9 seconds | 16 statements, 0.1 seconds |
| 2,000 | 9,344 statements, 11 seconds | 17 statements, 0.5 seconds |
| 5,000 | 23,344 statements, 37 seconds | 20 statements, 1.3 seconds |
| 20,000 | 93,344 statements, 4 minutes 42 seconds | 35 statements, 5 seconds |

Measured on 2026-12-24 with made-up data and PostgreSQL on the same computer. Two thirds of
the rows named an older version. Fetching all 20,000 again takes as long as the first time.

Hosted, each statement also travels to the database and back. If that takes 10
milliseconds, which is a guess, 20,000 transactions spend 16 minutes on it one at a time and
under a second in batches. The rows themselves are about 5 MB, and a small hosted database
is slower than this computer. Even at ten times the local time, 20,000 need under a minute
of the worker's 10. A sync in which 1,000 pending charges with answers post took 31 seconds
locally, and would take three to four minutes hosted.

## Accounts

`link_account` says which account holds each provider account's rows. RKI-9 must call it
for every account when it links a connection.

| Provider account | Effect on its transactions |
| --- | --- |
| Linked to an account | Stored |
| Linked to none, because its type or currency is not supported, or it may be a copy | Kept as gaps |
| Not linked at all, such as one opened later | The sync stops with `UnknownAccount` and stores nothing. Link the account and sync again |

Giving an account to one that had none clears the cursor, so that the next sync fetches the
history that was skipped. A sync never moves a link from one account to another. An account
can continue under a new ID from the provider, though, and an owner can change what they
said about that. [0021](0021-linking-a-bank.md) says when. Its old ID is then retired. If the provider lists that one again, the update counts as
failed, as with an ID that is not linked at all.

If the provider moves a transaction to another account, the old copy is hidden and the
owner's answers go with it. A posted row in one account does not take over the answers of a
pending row that was only ever reported in another account.

## Gaps

`unreadable_transactions` lists what exists at the provider but could not be stored,
including a row in another currency than its account. A stored version of the row stays.
An account with a gap is incomplete and must be shown that way. The signed-in API returns
only counts, never the provider's IDs. When an older version of the row is still stored in
another account, both accounts count it. The transactions of an account that waits for the
owner's answer are gaps too ([0021](0021-linking-a-bank.md)).

| Endpoint | Says |
| --- | --- |
| `GET /v1/accounts` | `unsaved_transactions` for each account |
| `GET /v1/transactions` | `unsaved`, by account. The account is null when the ledger cannot hold it |
| `GET /v1/overview`, `GET /v1/cash-flow` | The warning `unsaved_transactions` ([0011](0011-overview-and-coverage.md)) |

## Fetching everything again

A sync without a cursor returns the whole history, so it also replaces what is stored for
the connection. 0006 lists which rows stay. Rows that did not return are hidden, not
deleted, and come back with the owner's answers if the provider lists them again. Rows from
a [CSV import](0014-csv-imports.md) are never touched.

When an account goes on under a new ID, its transactions can get new IDs as well. Each new
one is paired with a hidden row of the same account, date, amount, merchant and status, and
takes the owner's answer from it. The row that counted last comes first, even without an
answer. So if the owner left a duplicate out and the bank later withdrew it, the real charge
still counts.

## Pending charges that never post

**They do not age out.** A pending charge stays until the provider removes it, replaces it or
leaves it out of a whole new history. It is listed as pending and is in no total
([0007](0007-cash-flow-and-transfers.md)), so an old one cannot distort spending.

Plaid says that a charge [can take up to fourteen
days](https://plaid.com/docs/transactions/transactions-data/) to post, and that it removes
the pending row even when it cannot match it to the posted one. Hiding a row by age would
be a guess, and it could drop a hold that still exists. In that unmatched case the
posted row does not name the pending one, so a category that the owner gave the pending
row does not carry over.

The owner can still choose to mark pending rows older than fourteen days as stale on
screen. That needs no change to storage or totals.

## Access

All three tables force row-level security, and their foreign keys include the owner. The API's
private login can link a bank, repair its connection
([0021](0021-linking-a-bank.md)) and read the gaps
([0022](0022-export-and-deletion.md)), but not read the cursor. The demo login has no
access.
`database.provision_worker` creates the worker's login
([0018](0018-bank-events-and-jobs.md)), which must be neither a superuser nor able to
bypass row security. A sync needs only this, and the tests run with that login.
The two policies keep it away from rows that came from a CSV import:

```sql
GRANT SELECT ON public.accounts, public.provider_accounts TO finance_worker;
GRANT SELECT, UPDATE (cursor) ON public.provider_connections TO finance_worker;
GRANT SELECT, INSERT, UPDATE (predecessor_source_id, currency, amount, posted_on,
    pending, merchant, provider_category, removed_at, current, link_number)
    ON public.transactions TO finance_worker;
CREATE POLICY worker_adds_synced ON public.transactions AS RESTRICTIVE
    FOR INSERT TO finance_worker WITH CHECK (import_id IS NULL);
CREATE POLICY worker_changes_synced ON public.transactions AS RESTRICTIVE
    FOR UPDATE TO finance_worker USING (import_id IS NULL);
GRANT SELECT, INSERT, DELETE ON public.category_overrides,
    public.transfer_links TO finance_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.unreadable_transactions
    TO finance_worker;
```

[0028](0028-provider-details.md) adds the columns for details.

Create its engine with `hide_parameters=True`, so that a database error does not put
transactions in the logs. Provider tokens are not stored here. RKI-9 decides where they go.

## Rollout and rollback

Apply 0007 before running a sync. The demo does not use these tables, so the
hosted demo can stay at an older revision.

To roll back, stop syncs, run `make db-rollback` at 0007, then revert the change and run
`make setup`. The downgrade stops without changes while any connection is stored, because
its transactions could no longer be corrected or removed. It also takes away the worker
login's access to write transactions, so run the statements above again after an upgrade.
