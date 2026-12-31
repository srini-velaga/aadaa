# 0044 · Recurring payments

For [RKI-113](https://linear.app/rkive15/issue/RKI-113). The owner wants every payment that
comes back in one place, with what it costs and when it is due. The code is
`financial_core.recurring`. Income that comes back is in [0055](0055-paydays.md).

## What is recurring

The owner approved this rule on 2026-12-27: **the same payee, at a steady rhythm, three
times.** It counts at once, without asking first, and a wrong one can be dropped.

Everything below is our own detail:

| Rhythm | Needed | Can come this much earlier or later |
| --- | --- | --- |
| Weekly | 3 | 2 days |
| Every two weeks | 3 | 3 days |
| Monthly | 3 | 5 days |
| Quarterly, twice a year | 3 | 10 days |
| Yearly | 2 | 10 days |

- **Two for a yearly one**, because three would take more than two years, and banks send at
  most two.
- **The amount has to be similar.** Three in a row cost the same, or up to 10% more or less
  than the one before, such as a price in another currency. Bills (housing, utilities and
  loans) can double or halve each time. In groceries, dining, transport, shopping and travel,
  only the same amount counts, because people also go back to a shop at regular times.
- **A new price** of at most twice or half the old one keeps it the same payment. It has to be
  paid twice before it can change again, unless it is a bill.
- **A missed time** is allowed for, however often that happens. When every second time is
  missed, it is no longer at that rhythm, and what comes after is looked at on its own.
- **A shop**, where the owner also pays many other times, needs four equal monthly payments, and
  has no other rhythm. With so many payments, two equal ones are a year apart by chance. An
  amount that is paid much more often than the rhythm, such as a bus fare, is not recurring.

Only rows that count as spending are looked at ([0007](0007-cash-flow-and-transfers.md)), so
transfers, card payments, pending rows and those the owner left out never are. Neither are
checks and cash, because they do not say who was paid. The payee is the one that the breakdown
shows ([0041](0041-cash-flow-breakdown.md)), whatever the account. Two subscriptions at one
payee stay apart by amount and day.

Money back is no payment. If it comes within 30 days and is as much as a payment, that payment
does not count either.

## What is said about it

| Field | How it is worked out |
| --- | --- |
| Expected amount | The last price. For a bill that varies, the middle one of the last six |
| Old price | The one before the last payment, if that was a new price and it does not usually vary |
| Next day | The middle one of what the last six payments point to. So a late one moves nothing, and the 31st stays the 31st after February |
| A year, a month | The expected amount times 52, 26, 12, 4, 2 or 1, and a twelfth of that |
| Stopped | It is more than 5 days later than it can be |

A payment is only said to have stopped if we would know about it. For an account at a linked
bank, that is until the bank last answered. For any other, it is until its newest row, so an
old upload does not end every subscription. After 62 days without news from the account, the
payment is not listed at all. One that stopped is listed for 90 days after it was due, unless
the same payee has a newer one.

What is expected is never part of income, spending or net worth.

## Limits

- If the price changes before the third payment, a subscription is found once the new price was
  paid three times.
- The first and the fifteenth look like every two weeks, and four weeks like a month.
- A payee that changes its name is another one.
- A yearly payment needs more than a year of history.
- The same purchase, made three times at a steady rhythm, looks like a subscription.
- Two months on and one off looks like two quarterly payments. Their cost is right.
- When every second time was missed, it takes three in a row until it is listed again.
- A habit that is often skipped can be put together in another way later. It can then be listed
  once more after it was dropped. In our trial, that took one skipped week or month in ten.

We tried the rule on 60 made-up households with two years of shopping and 11 subscriptions and
bills each. It found 97% of those, and one wrong one in every seven households. Real accounts will
differ.

Plaid sells recurring payments as an extra. Working them out ourselves costs nothing and also
covers uploaded files.

### Why a bill can be missing

Looked into for [RKI-211](https://linear.app/rkive15/issue/RKI-211) with made-up utility bills.
The rule above did what it says, from the ledger to the list and the next month. A bill is left
out when:

- it was not paid three times in a row, such as with a month missing among the first ones;
- its day moves by more than 5 days from one month to the next;
- its description has a word that changes each time, such as the month;
- it more than doubles or halves from one bill to the next;
- it has no category, so only amounts within 10% count;
- its account has had no news for 62 days.

Changing any of these is a change of the rule, which the owner approves first. The person can set the
bill's schedule themselves instead ([0048](0048-bill-schedules.md)).

## On Transactions

A payment that the API lists in a series has a repeat mark, and its details say when the next
one is due and link to its history, where it can be dropped. A matching name alone never marks a
row. The list carries the newest 12 payments of each series, so older ones have no mark.

## What is stored

Only that the owner dropped one: the random ID of its first payment, in `not_recurring`. The
payment stays dropped when it goes on, gets a new price or older history arrives, and when that
transaction is left out or paid back. A break can make it a new series of payments. The choice
covers that one too if it begins when the old one was due, also at a new price, or up to 90 days
later at a similar amount. What begins earlier is another payment. If it begins again later, it is a new one.

It is an answer like the others in [0009](0009-ledger-storage.md). It follows a transaction that
its source replaces, goes when its import is undone, and is limited to its owner by row security
and foreign keys. Exports have it as `payments_not_recurring`. The activity log records the
choice with the same ID.

| Request | Answer |
| --- | --- |
| `GET /v1/recurring-payments` | The payments, what they cost together, and what is due until the end of next month, or for 30 days if that is later |
| `PUT /v1/recurring-payments/{id}` | Takes `dropped`, and returns the list again |
| `GET /v1/demo/recurring-payments` | Those of the synthetic owner on the last day of the sample. None can be dropped |

A dropped one stays in the list, marked, so that it can be taken back.

## Rollout

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0028, after 0027. It adds an empty table. Then run this for a website login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, DELETE ON public.not_recurring TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT, INSERT, DELETE ON public.not_recurring TO finance_worker;
```

3. Deploy the worker, then the API. The new worker and the new API do not work without 0028,
   except for the demo.

## Rollback

Deploy the older website, API and worker. The table can stay, and that worker can still delete
accounts. `make db-rollback` at 0028 stops without changes while any choice is stored, because it
exists nowhere else.
