# 0056 · The next 30 days of cash

For [RKI-230](https://linear.app/rkive15/issue/RKI-230). Plenty in savings does not stop checking from
going below zero on the day the rent leaves. So each account is looked at on its own, from a balance
that is known and with movements that have a date. The code is `financial_core.cash_ahead`.

## The rule

- **Which accounts.** Open checking, savings and cash accounts, one at a time. They are never added
  up.
- **Where it starts.** The last balance of the account. For a bank, that is what has posted, as in
  [0017](0017-balance-snapshots.md). What posted on a later day than that is added. The day is that
  of New York, like the days of the balances.
- **When there is none.** The balance is unknown, not in USD, or too old: more than 2 days for a
  bank, and more than 7 for one that was typed in. Then the page says why, and shows no figure. In USD, what has a date is
  still listed.
- **Pending.** Money on its way out counts today, also when the owner left it out of spending. Money
  on its way in does not count until it posts.
- **Bills** are the payments of [0044](0044-recurring-payments.md) and
  [0048](0048-bill-schedules.md), on their day, if the last one left this account. One that is late
  counts today. A pending charge of the same payee, near the day of the bill or as late as it is waited for, and at most twice or
  half of the last one or of what is expected, is that bill, so only the charge counts. It can be in another account, such as a
  card. So is one that posted and is no spending, because the owner left it
  out or it is a transfer. So is one that posted too late to be found as this bill, with the same
  price or a similar one if that varies, if the money did not come back.
- **Pay** is what the owner confirmed in [0055](0055-paydays.md), on its day. Late pay does not count
  until it posts. Regular pay that nobody confirmed is named and does not count.
- **Card payments and transfers** count only if the owner plans them: how much, on which day, from
  which account, and to which one if it is theirs. A payment is never worked out from what a card
  owes. It counts in both accounts, and is no spending.
- **When a planned one arrives.** A posted transaction of exactly that amount, in that account and at
  most 5 days from its day, is it. So is a pending one that leaves. The closest day comes first, as
  long as no other one goes without, and no transaction is two of them. One that posted before the owner planned it, or
  before they chose this amount and these accounts, is something else. One that has left or
  arrived can be removed, but not changed.
- **When it doesn’t.** For 5 days it counts as due today. Then it stops counting, and the owner is
  asked to change or remove it. The same goes at once when the account that it leaves is closed.
- **Removed and brought back**, it keeps the day on which it was planned, so what arrived meanwhile is
  still the same one.
- **Where it arrives.** Each account waits for its own side, for those 5 days at most. A balance that
  was typed in after the other account had it has it too. One that posted in either account is never
  asked about.
- **Days.** Weekends and holidays move nothing. There is one figure for the end of each day, because
  nobody knows the order within a day.
- **What is shown.** The first day below zero, the lowest day, and the first day that is not below
  zero any more.

It always says that everyday spending is not in it, and that it is no promise. When the bank’s
transactions were read before its balance, or some could not be saved, it says that a payment can be
missing or count twice. It says the same of a balance that was typed in, while something that was due
by then has not arrived: the balance can have it already.

Nothing here changes a balance, a transaction, income, spending or net worth, and nothing moves money.
The [typical month](0045-looking-ahead.md) stays a figure of its own.

## Limits

- A bill counts in the account that paid it last. When it moves to another one, it follows after the
  first payment there.
- A bill that the owner also plans counts twice until its charge is there. Both are on that day, and
  the owner removes the plan. It is not guessed that two equal amounts are one payment.
- A charge can change its day when it posts. One that was pending while the owner planned another
  payment of the same amount for a day soon after can then be taken for that one.
- What makes a posted payment one of a bill is up to [0044](0044-recurring-payments.md) and
  [0048](0048-bill-schedules.md). One that they don’t find, such as one paid much too early, leaves
  the bill expected.
- A bill that is paid by a card is only in the card payment that the owner plans.
- An account that is kept by hand and without uploaded transactions can’t tell that a planned
  payment has left. The owner removes it, or it is asked about after 5 days.
- What posts on the day of the balance, but after it was read, is missing until the next reading.

## What is stored

`planned_payments` has the owner, a random ID, the account it leaves, the one it goes to if there is
one, the amount, the day, and the day it was planned. Everything else is worked out each time. One
that posted is removed with the next save, 30 days after its day, unless the owner still has to say
what happened to another one of that amount.

It is limited to its owner by row security and foreign keys, is in the
[export](0022-export-and-deletion.md) as `payments_you_planned`, and is erased with the owner. When
two accounts of a bank turn out to be one ([0021](0021-linking-a-bank.md)), it follows. The
[log](0031-activity-log.md) has only its random ID.

## API

| Request                            | Answer                                                                                                           |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `GET /v1/cash-projections`         | Each account with its days, what is expected and what is left out, and the planned payments that have not posted |
| `PUT /v1/planned-payments/{id}`    | Saves one under an ID that the website makes. Repeating it is safe                                               |
| `DELETE /v1/planned-payments/{id}` | Removes it                                                                                                       |

The last two return what the first does. A person can have 100 planned payments. The demo has none of
this.

## Rollout

0. The privacy policy names the payments and transfers that someone plans. Everyone with an account
   gets an email before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0033, after 0032. It adds one empty table. Then run this for a website login created before
   it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON public.planned_payments TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one missing
login undoes everything that is sent together:

```sql
GRANT SELECT, UPDATE (from_account_id, to_account_id), DELETE
    ON public.planned_payments TO finance_worker;
CREATE POLICY worker_erases ON public.planned_payments AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = planned_payments.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new worker and the new API do not work
   without 0033, except for the demo. The website leaves the 30 days out while the API doesn’t have
   them.

## Rollback

Deploy the older website, API and worker. The table can stay, and the older worker can still delete
accounts. When it finds that two accounts are one, a planned payment of the account that goes is lost.
`make db-rollback` at 0033 stops without changes while any planned payment is stored, because it
exists nowhere else.
