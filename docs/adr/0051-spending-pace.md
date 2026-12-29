# 0051 · Am I spending faster than usual?

For [RKI-224](https://linear.app/rkive15/issue/RKI-224). Trends compares what was spent so far this
month with the usual pace, day by day. The code is `financial_core.pace`. The screen is
[This month](../design.md#trends) in Trends.

It says what happened, not what to do. There is no limit, no alert, and no line after the last known
day of this month.

## The usual pace

The owner of aadaa decided on 2026-12-29: the usual pace is the middle amount of the last six full
months, and it takes at least three. That is the rule of [0043](0043-alerts.md#the-usual-month) and
[0045](0045-looking-ahead.md), with their full months. Below zero counts as zero there and here.

It is worked out for each day of the month, from what each of those months had spent by that day. So
rent on the first is in the usual pace from the first.

Everything below is our own detail.

- **What counts** is the spending of the month in [Cash flow](0007-cash-flow-and-transfers.md).
  Refunds lower it on their day, so the line can go down and below zero. Transfers and excluded rows
  are in neither side.
- **Months of other lengths.** The last day of this month stands for the end of every other month.
  In February, its last day has all that January had. In a month with 31 days, April has nothing
  more on the 31st. The usual pace therefore ends at the middle of whole months.

## Until which day

A bank that was last heard from on the 12th says nothing about the 15th. So both sides stop at the
**last day that every account is known**, and the comparison is of that day.

- Every account that was spent from in this month, the last one or a month behind the usual pace
  holds it back. A card whose bank went quiet would otherwise look like saving.
- Before there is a usual pace, only this month and the last one count for that.
- When nothing was spent in any of them, every open USD account with transactions has to be known.
  Then the month has a known zero.
- A linked account is known until its last successful update, a closed one until today, and any other
  until its newest row. This is `known_until` of [0044](0044-recurring-payments.md).
- When that day was before this month, nothing is compared, because the end of the last month may be
  missing too. The accounts behind it are named.
- After it, what is already known of this month is not drawn, because it is not all.

Late rows, corrections and answers about transfers change both sides on the next read. Nothing is
stored.

## Limits of this

- Days are UTC days, as everywhere on the server.
- A purchase counts on the day it was posted, and pending ones don't count. The last days can still
  grow, while the months before are complete. So the comparison can be a little too low.
- When a bank transaction of one of the shown months could not be saved, the answer is marked
  `partial` and the page says that the amounts can be wrong. The month still counts.
- An account without transactions and other currencies are missing on both sides. The coverage below
  the figure says so for this month.
- An account that is no longer used and has no working bank link hides the comparison until it is
  archived, or for up to six months. That can be an upload, a typed-in one, or one whose bank was
  disconnected. Nothing tells it apart from one that waits for news, so the page says to archive it.
- A new card hides the comparison until three full months have it.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/cash-flow/pace` | Every day of this month with what was spent, the usual and the difference. The months behind it, and the accounts that hold it back |
| `GET /v1/demo/cash-flow/pace` | The same for the synthetic owner on the last day of the sample |

Neither takes anything, so no address has private detail. The website works out no money of its own.

## Rollout and rollback

There is no migration and nothing new is stored. Deploy the API, then the website. With an API that
doesn't have it yet, Trends opens on History, and This month says that it could not load. To roll
back, deploy the older website, then the older API.
