# 0043 · Alerts on Overview

For [RKI-194](https://linear.app/rkive15/issue/RKI-194). The owner wants to be told when
spending is out of the ordinary or pay has arrived, in a few short lines. A click opens
the chart behind the alert and marks it as read. The code is `financial_core.alerts`.

Since [RKI-218](https://linear.app/rkive15/issue/RKI-218) the full list stays closed on Overview, and
only a bank that needs a new sign-in stands [above it](../design.md#alerts) until that is solved.

| Alert | Told when | Until |
| --- | --- | --- |
| Bank sign-in | A bank sends nothing until the owner signs in there again | It works again |
| Above usual | A category is at least $50 and at least 20% over its usual month | The month ends |
| Usual reached | A category has reached its usual month with a week or more left, and at least 20% of it usually comes later | The month ends, or it is above usual |
| Paycheck | $100 or more of income came from a source that also paid 5 to 45 days before | A week later |
| Price rise | A [recurring payment](0044-recurring-payments.md) that usually costs the same went up by $1 or more | A month later |
| New quarter | A quarter of a [picked card](0047-card-rewards.md) with rotating categories begins in two weeks or less, or has begun | It ends, or the owner added a category for it |

They are listed in this order, the largest difference first. Of the quarters, the newest comes first,
and then the highest rate.

## The usual month

The usual month is the middle amount (the median) of a category's last six full months. The
owner approved this rule on 2026-12-27.

- With an even number of months, it is halfway between the two in the middle, in whole cents.
  A month without the category counts as zero, but some earlier month has to have it. One that
  was never used before can be new only as a label, such as a category the owner just added.
- It takes at least three full months. Until then there is no spending alert. When a month is not
  full, an earlier one takes its place.
- A month is not full when an account that was used for the category, in that month or in this
  one, has its first row more than a week into that month. This is the rule of
  [0041](0041-cash-flow-breakdown.md#what-is-compared), but for one category, so that a new card
  hides only what it was used for.
- We considered the average. One car repair would raise it for half a year.

The amounts are those of the breakdown, so an alert and the chart it opens agree.
[0007](0007-cash-flow-and-transfers.md) still decides what counts.

## Few alerts

The limits in the table are ours, not the owner's. They keep the list short:

- Rent and other bills reach their usual month on the day they are paid. Nothing usually comes
  after that, so nobody is told.
- A category that is usually empty has to have more than in any earlier month.
- Spending without a category has no usual month.
- A category has one of the two alerts at a time. When the first becomes the second, it is new.
- The usual month counts as reached on the day since which it has been, so a refund can undo it.
- Of each source, only its newest pay is told. What comes on two days in a row is one paycheck,
  told by its larger part. So is less than half of what came up to three days before. Pay that was
  taken back in full is not told.
- Interest and dividends are not pay. They are known by their names only.

## A payment that went up

Added for [RKI-197](https://linear.app/rkive15/issue/RKI-197). It uses the recurring payments of
[0044](0044-recurring-payments.md) as they are. The details here are ours, not the owner's:

- It has to go up by at least $1.
- The old price has to have come twice in a row, because the first payment can be for a part of the
  month. For a yearly payment that was made only twice, once is enough.
- A bill that varies is never told. That is one whose last six payments do so in 0044, or one with a
  new price in half or more of all its payments. So a power bill that costs the same all summer is
  not said to go up in autumn.
- Only the newest change of the price counts. If the payment got cheaper since, nothing is told.
- One that was dropped or has stopped is not told.
- The month begins on the day when the new price was first paid. A second rise is a new alert.

## New categories of a card

Added for [RKI-203](https://linear.app/rkive15/issue/RKI-203), which the owner suggested. Some cards
have new bonus categories each quarter that have to be activated at the bank. The
[list of cards](0046-card-list.md) never says which they are, so the alert names only the card, the
rate and the quarter. It leads to the form where the owner adds the categories. The details are ours:

- Two weeks leave time to activate, and by then the bank has usually named the categories.
- One alert for each card and quarter, with the highest rate that rotates. In the last two weeks of a
  quarter there can be two, because a category for the current one still changes the estimate.
- A category is for a quarter if it begins in it or lasts until its end. One without dates is for every
  quarter. One that only runs into the first days was for the quarter before.
- It has to have the rate that rotates, as in 0047. Any other rate that the owner added says nothing
  about the quarter. If the list changed the rate since, the earlier one counts too.
- A card with a chosen category has no alert, and neither has an archived account.

After it, 0047 takes the categories as activated.

## Limits

- Banks report transactions one to four times a day, so an alert can come hours later.
- The first pay from a new source is not told, and neither is the first use of a category.
- Two people who are paid by one employer on the same day or the next look like one paycheck. The
  parts of one that arrive further apart look like two.
- Pay that follows a much larger bonus by up to three days looks like a part of it. When pay is
  taken back, the newest one with that amount counts as the one.
- Pay without a name, or with one that changes each time, is not recognized. A regular income
  that is not pay, such as a pension, is.
- A bill that is paid once a year, or twice in one month, is above usual in its month. If its
  category is otherwise empty, that is so only when it costs more than before.
- Transactions that moved to another category count for the month in which they were posted. While
  only some of them have moved, the usual month of the new one is too small.
- An account whose history has a gap, such as one from two CSV files, counts as zero in between.
- Months are those of UTC, as in the breakdown.
- A power bill with less than a year of history can look steady, and then it is said to go up.
- A yearly payment that goes up every year is told only the first time, because then it varies.
- A rise that was read shows again if the bank lists that payment under another ID.
- Quarters are those of the calendar. If the list doesn't call a rate rotating or quarterly, nothing is
  told.
- A category without dates at the rate that rotates ends the alerts of that card for good, also if it
  was meant for a fixed rate that is as high.

## What is stored

An alert is worked out whenever it is read. Only its ID and the time are stored once the owner has
read it, in `alert_reads`. The ID names the kind and then the category and month, a code for the
source of pay and its first day, the random ID of the first transaction with a new price, a code
for the account with its card and the first day of the quarter, or the connection and when it last
worked. It stays the same while the alert says the same thing, so a
larger amount does not bring it back, and a bank that breaks again does.

Rows older than 62 days are deleted when another alert is read, unless that alert is still
there. Exports have them as `alerts_you_read`, and they are deleted with the account.

| Request | Answer |
| --- | --- |
| `GET /v1/alerts` | Every alert there is now, each with whether it was read |
| `POST /v1/alerts/read` | Marks the one with this `id`, and returns the list |
| `POST /v1/alerts/reset` | Brings all of them back, and returns the list |
| `GET /v1/demo/alerts` | Those of the synthetic owner on the last day of the sample. None is ever read |

The ID is in the body because addresses end up in the logs of the host. An ID that is not in
the list is not stored.

## Rollout

0. The privacy policy names the alerts that people have read. Everyone with an account gets an
   email before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0027, after 0026. It adds an empty table. Then run this for a website login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT (owner_id, alert), DELETE ON public.alert_reads TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE ON public.alert_reads TO finance_worker;
CREATE POLICY worker_erases ON public.alert_reads AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = alert_reads.owner_id
    ));
```

3. Deploy the worker, then the API. The new API does not work without 0027, except for the demo. Since
   the alerts about new quarters, it also needs 0030 with its [grants](0047-card-rewards.md#rollout).

## Rollback

Deploy the older website, API and worker. `make db-rollback` at 0027 removes what was read, so
those alerts show again after the next update.
