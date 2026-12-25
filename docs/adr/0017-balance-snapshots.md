# 0017 · Balance snapshots and broken connections

Proposed for [RKI-13](https://linear.app/rkive15/issue/RKI-13). It extends the balance
rules of [0005](0005-manual-balance-entries.md) to bank connections and adds to the sync
from [0016](0016-transaction-sync.md). `finance_worker.refresh` fetches and
`database.refresh` stores. The worker calls both ([0018](0018-bank-events-and-jobs.md)).

## One snapshot a day

A provider's balance has two times:

- `source_at` is when the provider says that the balance was true.
- `observed_at` is when we saved it, set by the database clock as in 0005.

They differ during an outage, when a provider keeps answering with an old balance. The
snapshot belongs to the day of `source_at`, so an old balance never looks like today's.

Amounts go into `balance_observations`, which stays append-only, so totals and history
work as before. `balance_snapshots` holds one row for each account and day. It points at
the entry that closes that day and keeps its `source_at`.

| Reading | Effect |
| --- | --- |
| Same day and amount as the last one | At most, `source_at` moves forward |
| Same day, another amount | A new entry closes the day |
| A new day | A new entry and snapshot, even for the same amount |
| Older than the account's last reading | Ignored |
| Dated in the future | Treated as read now |
| No amount, or in another currency than the account | Saved as unknown, which 0005 never replaces with an older value |

Runs for one connection take turns while saving, so overlapping runs add nothing twice.

**A day ends at midnight in New York.** In UTC, a balance read in the evening would
already carry tomorrow's date for an owner in the US. Changing the zone later affects new
readings only.

## When a balance is stale

A stale balance still counts in every total. The overview then adds a `stale_balances`
warning, and `GET /v1/connections` marks the account. Age is measured from `source_at`,
so this also catches a provider that answers with old data.

| Account | Warn after |
| --- | --- |
| Checking, savings, cash, credit card | 2 days |
| Investment | 4 days, because markets close for up to three around a holiday |
| Loan, mortgage, other asset, other debt | 7 days |

These targets are defaults, in `financial_core.connections`. The owner still has to
confirm them. Balances entered by hand have no target.

## When a connection breaks

`refresh_connection` tries once and records the result:

| Result | State | Next attempt |
| --- | --- | --- |
| Success | `active` | In 12 hours |
| Outage or other failure | `active` | After 15 minutes, 1, 4 and 12 hours, then daily for 6 days |
| The 11th failure in a row | `paused` | None. The API offers `retry` |
| The sign-in expired | `reauth_required` | None. The API offers `reconnect` |
| Access was revoked | `disconnected` | None. The institution must be linked as new |

A provider can ask for a longer wait, up to a day. While a connection is failing, an extra
attempt before the planned one does not count as another failure, so repeated webhooks in a
short outage cannot pause it. The database allows a next attempt only
on an active connection, and a refresh of any other one returns without asking the
provider. `resume_connection` makes a paused or repaired connection due at once.

A run saves its result only if nothing else changed the connection meanwhile. Otherwise a
slow run could ask for a new sign-in just after the owner had finished one.

Balances are saved before the transactions sync, in their own database transaction, so a
sync that fails does not hold them back. An account that is not linked yet makes the
refresh fail, but the balances of the others are saved.

## For later tickets

- **RKI-9** calls `resume_connection` after a repaired sign-in, and links accounts that
  were opened later.
- **RKI-10** calls `refresh_connection` for each of `due_connections`, or at the returned
  `next_attempt_at`. A run that is killed records nothing, so its queue needs a retry
  limit too. A webhook may refresh an active connection before its next attempt is due.
- Both buttons need an endpoint. [0021](0021-linking-a-bank.md) adds them.

## Access

`balance_snapshots` forces row-level security. The worker's login needs this in addition
to the statements in 0016. `database.provision_worker` runs both
([0018](0018-bank-events-and-jobs.md)):

```sql
GRANT UPDATE (state, failures, next_attempt_at, last_success_at)
    ON public.provider_connections TO finance_worker;
GRANT SELECT, INSERT (owner_id, account_id, currency, amount, as_of, note,
    request_id) ON public.balance_observations TO finance_worker;
GRANT SELECT, INSERT, UPDATE (observed_at, source_at)
    ON public.balance_snapshots TO finance_worker;
```

[0028](0028-provider-details.md) adds a day's credit limit and when the bank's permission
runs out.

The private login reads connections, without the sync cursor.
[0021](0021-linking-a-bank.md) lets it do more. Run this for one provisioned before 0008, and again after a downgrade and upgrade:

```sql
GRANT SELECT ON public.provider_accounts, public.balance_snapshots TO finance_private;
GRANT SELECT (owner_id, id, state, failures, next_attempt_at, last_success_at)
    ON public.provider_connections TO finance_private;
```

## Rollout and rollback

Apply 0008 before deploying this code where people sign in. Private requests return 503
until then. The demo does not use these tables, so the hosted demo can stay at an older
revision.

To roll back, stop refreshes, run `make db-rollback` at 0008, then revert the change and run
`make setup`. Balances and their days stay. Their source times and the state of each
connection are lost, and the next refresh finds both again for the current day.
