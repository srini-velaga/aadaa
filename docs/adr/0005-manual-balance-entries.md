# 0005 · Manual account types, archiving and balance corrections

Proposed for [RKI-33](https://linear.app/rkive15/issue/RKI-33). Extends
[ADR 0002](0002-money-and-ownership.md).

## Account types and signs

Assets are checking, savings, cash, investment and other_asset. Debts are
credit_card, loan, mortgage and other_debt. Every debt follows the existing
card rule. Store the amount owed as a positive number and negate it once, in
`Account.contribution`. Callers must not negate it again.

A negative debt keeps its ADR 0002 meaning, a credit in the person's favor that
raises net worth. Storage never changes a sign. The merged forms accept a minus
sign on a debt, and their card fixture uses one for money owed. RKI-40 and
RKI-29 must explain or reject that input before saving it.

## Correction rule

`balance_observations` is append-only. Each entry has two times:

- `as_of` is the calendar date the balance applies to, chosen by the person.
- `observed_at` is when we learned it. The database clock sets it on insert.

A correction is a new entry with the same `as_of`. For each account and date,
show the entry with the latest `observed_at`. The current balance is the shown
entry with the latest `as_of` on or before the requested day, so a backdated
correction never replaces a newer balance. A shown entry with a null amount
means unknown. Never fall back to an older value.

`database.balances` holds these rules. Use `shown_balances` for history and
`accounts_on` for totals. The private login may insert and read entries but has
no permission to update or delete them, or to choose `observed_at`.

`observed_at` relies on one database clock. If it moves backwards, a correction
made inside that window could sort before the entry it corrects. Nothing is
lost and entering the correction again fixes it.

Two entries of one account never share an `observed_at`. If the clock reads the same
microsecond twice, `record_balance` stores the second entry with a later reading.

## Retried saves

A client can send a UUID with each save, stored as `request_id` and unique per
owner. `record_balance` returns the stored entry when the ID repeats, even if a
correction followed, and raises `RequestConflict` when the details differ. Two
owners can use the same ID without affecting each other. To make creating an
account safe to retry, use the request ID as the account ID as well.

## Archiving

`archived_at` removes an account from net worth and from its coverage gaps.
Entries stay and remain readable. Keeping the time, not a flag, lets a later
history view decide which days the account still counted. Storage accepts new
entries for an archived account. The API decides whether to allow them.

The owner can take it back ([RKI-249](https://linear.app/rkive15/issue/RKI-249)).
`POST /v1/accounts/{account_id}/restore` clears `archived_at`, so the account counts again on
every day since its first balance, as if it was never archived. The history then has no gap
that looks like money lost and found again. Its entries never changed, and its last balance
keeps its own date. The [activity log](0031-activity-log.md) has both steps. An account that a
bank's account continues can't be restored this way, because the money would count twice. The
answer about the two can still change.

If a bank's account turns out to be a typed-in one, that one is archived and counts until the
bank's first balance ([0034](0034-typed-in-accounts-at-a-bank.md)).

## Rollout and rollback

Revision 0003 dates existing entries by the UTC day of `observed_at`. Amounts
and times do not change. Apply it before deploying code that uses the new
columns. An administrator must run these grants for a private login provisioned
before 0003, and again after any downgrade and upgrade, because dropping a
column drops its grants:

```sql
GRANT SELECT, INSERT (owner_id, account_id, currency, amount, as_of, note,
    request_id) ON public.balance_observations TO finance_private;
GRANT INSERT, UPDATE (archived_at) ON public.accounts TO finance_private;
```

To roll back, stop writes, run `make db-rollback` at 0003, then revert the change
and run `make setup`. The demo returns 503 between those steps because this code
needs 0003.

The downgrade stops without changes if any account uses a new type, is archived
or has an institution name, or if any entry has a note or a date other than its
UTC entry day. Revision 0002 would drop those details or count them wrongly.
Export or remove them first. Stored request IDs are dropped.
