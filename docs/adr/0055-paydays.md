# 0055 · Repeat income and the next payday

For [RKI-229](https://linear.app/rkive15/issue/RKI-229). A cash projection needs to know when pay
arrives. A pattern in the past is no promise, so the owner confirms it first. The code is
`financial_core.paydays`.

## The rule

- **A suggestion** needs at least three deposits in a row, from one source into one account, at a
  regular distance:

  | How often | How far off a deposit can be |
  | --- | --- |
  | Weekly | 2 days |
  | Every two weeks | 3 days |
  | Twice a month, on the same two days of the month | 3 days |
  | Monthly | 5 days |

  A deposit on the Friday before a weekend is on time. Only the newest six are looked at, and at
  most one in three can be something else, such as a bonus. Each is at least $100, and at most twice
  or half the one before. If the next one is overdue for so long that it was missed, nothing is
  suggested. Deposits on the same day or the next are
  one payday, and the one that is most like the usual amount counts.
- **What counts** is what [0007](0007-cash-flow-and-transfers.md) counts as income. So transfers,
  card payments, refunds, pending rows and money from people don’t. A deposit that the same source
  took back, interest and dividends don’t either. The names are those of
  [0043](0043-alerts.md).
- **Which rhythm.** The one that explains the most deposits, then the one that is the fewest days
  off. If two fit equally well, both are named and the owner chooses.
- **Nothing is expected until the owner confirms it.** They see the deposits, and set how often, the
  next day, and whether the amount varies. They can also start from any income deposit. A deposit since
  the last payday that was left out of a suggestion, such as a bonus, stays out of the payday unless
  the owner picks it. So the next payday is the one that was suggested. The usual amount within the
  days that a payday allows, such as before a holiday, is the pay of that day already.
- **The amount** is the last one, or what the owner typed until the next deposit arrives. If it varies, it
  is the middle one of the last six. It is suggested as varying
  while the last two differ. If the owner picked more than one for the same day, the one most like
  the others counts.
- **What belongs to a payday** later comes from the same source into the same account, is at most
  twice or half the one before, and is within 3 days of the expected day for weekly pay, 5 for every
  two weeks or twice a month, and 10 for monthly. Each day takes one deposit, and a deposit belongs
  to one payday. This is the matching of [0048](0048-bill-schedules.md), with the same choice of the
  closest amount and then the closest day. The first deposit after a save can also be like the typed
  amount. If only that let it in, such as a bonus, the one after it can be like the usual amount
  again. The same goes for one that the owner picked. Until two in a row are alike, the next one can
  be like either of the last two.
- **The same source** means the same description without numbers, or one with all the words that the
  picked ones share. Words that only say that it is pay, such as “payroll”, name nobody. A deposit
  without any description belongs to a payday only when the owner picks it.
- **The end of a month.** The 31st is the last day of a shorter month. If the next day is the last
  one of a short month, it is meant as that when it explains the deposits at least as well.
- **Twice a month** has the two days that the owner set, or those that were seen. Another next day takes
  the place of the closer one, also across the end of a month, and the other one stays if they are
  still 10 to 21 days apart.
- **A deposit that fits two paydays** belongs to the one that was saved first. After an undo, a
  deposit that another payday has by then stays there.
- **Weekends and holidays** move no day. Pay that arrives early is the pay of its day.
- **Late.** When the day has passed without a deposit, it is not counted on until it posts. The next
  one still is. It stays late until a deposit arrives or it has stopped. Without news from the account
  since that day, nobody can tell, and it says so. It says so from the second day on, because days
  are counted in UTC and it can still be payday where the owner is.
- **Stopped.** After two in a row did not come, 5 days beyond how far off they can be. Without news
  from the account, nothing is missed. A payday whose account is closed has stopped too. If a deposit
  arrives after all, it goes on.
- **Skipped days** are neither expected nor missed. A save drops those up to the newest deposit and
  those that are no payday any more. **Paused** means that nothing is expected.
- **More from the same source.** While a payday goes on, the rest of its source is not suggested. Once
  it has stopped, regular deposits that never fit can be a new one, such as after a much higher amount.
  Those that the owner took out are not suggested.
- **Dismissed.** Nothing is suggested for that source and account, until the owner takes it back. This
  stays when the deposit that stands for it stops counting as income.

**The pay of next month** is every payday of that calendar month, counted as in the
[monthly plan](0058-monthly-plan.md): the expected amount on each day that is not skipped, from paydays that are
not paused or stopped. The website sets it beside the [estimate](0045-looking-ahead.md) of that
month. It shows the difference only while no payday has stopped, because pay that may be missing
would make it too low.

Nothing here changes a transaction, income, spending, what was saved, or the typical month of
[0045](0045-looking-ahead.md).

## Limits

- Pay every four weeks or every quarter is not suggested. Neither are two rhythms of one source.
- When a description changes completely, or pay goes into another account, it is a new payday.
- Pay that is split between two accounts is two paydays.
- A public holiday is not known, so pay that came earlier shows only once it posts.
- Weekly pay that is 4 days late is closer to the next payday, and counts as that until another one
  arrives.
- Taking back a change makes the payday the one that was saved last. So if a deposit fits two, it can
  then belong to the other one.
- An account without a bank connection has news until its newest transaction.

## What is stored

| Table | Content |
| --- | --- |
| `paydays` | The owner, a random ID, the rhythm, the next day when it was saved, the days of the month, whether it varies, an amount if they typed one, when it was paused, its turn among the owner’s paydays, and the skipped days |
| `payday_deposits` | The owner, the payday, a transaction, and whether it is one of the payday or not |
| `not_paydays` | The owner and one deposit of each source that they dismissed |

Suggestions, states and what fits are worked out each time and not stored. The answers follow a
transaction that its source replaces and go when its import is undone, as in
[0009](0009-ledger-storage.md). A payday without any goes too. All three tables are limited to their
owner by row security and foreign keys, are in the [export](0022-export-and-deletion.md) as
`paydays_you_set_up`, `payday_deposits_you_chose` and `paydays_you_dismissed`, and are erased with the
owner. The [log](0031-activity-log.md) has the random ID, or that of the dismissed deposit.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/paydays` | The confirmed paydays, the suggestions, the newest deposit of other sources, and the pay of next month |
| `POST /v1/paydays/preview` | What a payday would be with these deposits, and other income in the same account. It suggests what is left out. Nothing is stored |
| `PUT /v1/paydays/{id}` | Saves it under an ID that the website makes. Repeating it is safe |
| `DELETE /v1/paydays/{id}` | Removes it |
| `PUT /v1/payday-suggestions/{deposit id}` | Dismisses the suggestion for the source of this deposit, or takes that back |

The last three return what the first does. A person can have 50 paydays. The demo has none.

## Rollout

0. The privacy policy names the paydays that someone sets up. Everyone with an account gets an email
   before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0032, after 0031. It adds three empty tables. Then run this for a website login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, DELETE ON public.paydays, public.payday_deposits,
    public.not_paydays TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT, INSERT, DELETE ON public.payday_deposits, public.not_paydays
    TO finance_worker;
GRANT SELECT (owner_id), DELETE ON public.paydays TO finance_worker;
CREATE POLICY worker_erases ON public.paydays AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = paydays.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new worker and the new API do not work
   without 0032, except for the demo. The website leaves paydays out while the API doesn’t have them.

## Rollback

Deploy the older website, API and worker. The tables can stay, and the older worker can still delete
accounts. It leaves an answer with a transaction that is replaced, so a picked deposit can go from a
payday. `make db-rollback` at 0032 stops without changes while any payday or dismissal is stored,
because it exists nowhere else.
