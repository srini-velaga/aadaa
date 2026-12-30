# 0058 · Monthly plan

For [RKI-233](https://linear.app/rkive15/issue/RKI-233). Some people want to know what is left of a
month once its bills and savings are taken off. The plan is off until someone turns it on. It shows
“Remaining in plan”, and never says that money is safe to spend. The code is
`financial_core.monthly_plan`.

## The rule

**Remaining = planned income − spent so far − bills still due − savings reserved.** For January that
is $6,000 − $1,500 − $1,800 − $700 = $2,000.

- **Month.** The calendar month in New York, as in [0056](0056-cash-ahead.md). What was left or
  overspent last month is not carried over.
- **Planned income** has two parts, shown apart: all income that posted this month, and the
  [paydays](0055-paydays.md) that were confirmed and are still to come this month. When expected pay
  arrives, it moves from one part to the other. Late pay stops counting until it posts.
- **Spent so far** is the spending of Cash flow for this month: purchases less refunds. Card
  payments and transfers are not in it. Pending charges are named, and count once they post.
- **Bills still due** is every [recurring payment](0044-recurring-payments.md) expected until the end
  of the month, from any account or card, and those that are late. A bill that posts moves to “spent”,
  so the result stays the same unless its price changed. One that never came is not expected any more
  after a while, such as 10 days for a monthly one. Then it is named, because more seems to be left.
  The same goes at once when its account is closed, except for a bill that the owner set up, because
  it can be paid from elsewhere. For a weekly bill, every day of the month is named.
  One that posted too late to be found as this bill is spent, so it is not due as well, as in
  [0056](0056-cash-ahead.md). A bill that has stopped is named for one more month, because it can
  have come in a way that was not found. The owner can then pick its payments.
  One that posted and is no spending, because the owner left it out or it is a transfer, is not due.
  While a payment is pending or waits for an answer, it is not spent yet, so its bill is due with what
  it costs. For the days after it, it counts as if it had posted. So the result stays the same when it
  posts, or when the answer is that it was no transfer. It is then not also named as left out. One that
  is pending for more than 30 days is forgotten and pays no bill.
- **Savings reserved** is this month’s amount of each [goal](0057-savings-goals.md), already added or
  not. Moving money to savings is a transfer, so it never counts twice.
- **Typical spending** is not taken off. Whoever reads the plan decides what the rest is for.

**No amount** is shown when no payday is confirmed and the owner did not say that they expect no
income, when a payday has stopped, or when a bank had no news for more than 2 days. A bank counts
while one of its accounts is open and the owner did not disconnect it. The lines stay, with what is
missing.

**Below zero** it says “Over plan by $150”. When a cash account falls below zero in its
[next 30 days](0056-cash-ahead.md), the plan says so too, even when it is positive.

## Turning it on and off

Before turning it on, the owner sees the paydays, bills and goals that it covers, and says that they
are complete. They can say so again later. Turning it off deletes that, and keeps the paydays, bills,
goals and transactions. Nothing else in the app changes with it.

## Limits

- A bill that aadaa has not found and nobody set up is missing until it posts.
- What makes a posted payment one of a bill is up to [0044](0044-recurring-payments.md) and
  [0048](0048-bill-schedules.md). One that they don’t find, such as one paid much too early or one that
  is very late and has a new price, is spent while its bill stays due as well. So too little is left,
  until the owner picks the payment for the bill or the bill is not expected any more.
- A one-off payment planned for the [next 30 days](0056-cash-ahead.md) is named, and counts once it
  posts. A goal without an amount for this month and transactions that are not in dollars are named
  too, and nothing is taken off for them.
- Transactions that wait for an answer, cards whose purchases are missing, and rows of a bank that
  could not be stored are named. They do not take the amount away.
- Accounts without a bank have no news of their own. The owner keeps them up to date. Until then, a
  bill that is late for long enough is not expected any more there either, and is named. After 62 days
  without anything new, [0044](0044-recurring-payments.md) says nothing about its bills, and nor does
  the plan.
- A deposit of more than twice the usual pay is not taken for that pay, see [0055](0055-paydays.md). So
  pay that comes with a large bonus is still expected until its day has passed.
- What the owner left out can be taken for a bill of the same payee near its day, at up to twice or half
  its price, as in [0056](0056-cash-ahead.md).
- Past months are not kept. The plan of a month that is over can’t be read again.

## What is stored

`monthly_plans` has one row for each owner who turned it on: the owner, the day it was checked, and
whether they expect no income. Never an amount. It is limited to its owner by row security and a
foreign key, is in the [export](0022-export-and-deletion.md) as `monthly_plan`, and is erased with the
owner. The [log](0031-activity-log.md) says that it was checked or removed.

## API

| Request                   | Answer                                                                                                 |
| ------------------------- | ------------------------------------------------------------------------------------------------------ |
| `GET /v1/monthly-plan`    | Each line with what it adds up, what is missing, and what is left. While it is off, there is no amount |
| `PUT /v1/monthly-plan`    | Turns it on, or notes that it was checked again                                                        |
| `DELETE /v1/monthly-plan` | Turns it off                                                                                           |

Repeating any of them is safe, and each returns the plan. The demo has none of this.

## Rollout

0. The privacy policy names the monthly plan. Everyone with an account gets an email before this
   starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0035, after 0034. It adds one empty table. Then run this for a website login created before
   it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON public.monthly_plans TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one missing
login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE ON public.monthly_plans TO finance_worker;
CREATE POLICY worker_erases ON public.monthly_plans AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = monthly_plans.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new worker and the new API do not work
   without 0035, except for the demo. The website leaves the plan out while the API doesn’t have it.

## Rollback

Deploy the older website, API and worker. The table can stay, and the older worker can still delete
accounts. `make db-rollback` at 0035 stops without changes while any plan is on.
