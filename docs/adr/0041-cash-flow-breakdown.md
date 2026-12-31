# 0041 · Cash flow by category, period and vendor

For [RKI-192](https://linear.app/rkive15/issue/RKI-192). The owner wants to see where
money goes each month, what changed since the month before, and who it went to. The code
is `financial_core.breakdown`.

| Endpoint | Returns |
| --- | --- |
| `GET /v1/cash-flow/breakdown?interval=` | Every month, quarter or year with its income by source and spending by category, each beside the period before |
| `GET /v1/cash-flow/vendors?period=&category=` | Who the spending of one category went to in one period, with the transactions |
| `GET /v1/cash-flow/merchants?period=` | The five merchants with the most spending in one period, whatever the category, with the transactions |
| All under `/v1/demo` | The same for the synthetic owner, without sign-in |

## No new money rule

[0007](0007-cash-flow-and-transfers.md) decides what counts. `cash_flow` returns the rows
behind each total, and the breakdown only groups those, so it cannot disagree with
`/v1/cash-flow`. The owner's own categories ([0039](0039-own-categories.md)) are shown as
themselves. Nothing is stored. The website adds up nothing itself: it gets each
amount, the one before and the change.

All periods come in one answer, because a click on an arrow should not wait. Vendors come
when a category is opened. Their transactions are limited to the newest 50, with the count
of all of them.

## What is compared

Each period is compared with the one before it, not with an average. It is the comparison
the owner asked for, and it needs no explanation.

- While a period has not ended, it is compared with the same days of the one before. On
  November 27 that is October 1 to 27. Where the earlier month is shorter, all of it counts.
- A category that only the period before has is listed with zero, so that its fall shows.
- There is no comparison with a period without a posted USD row.
- There is none either when an account that was spent from has its first row more than a
  week into the earlier period. A bank can give 90 days of history while another gives two
  years. Its earlier spending would then be missing and look like a rise.

The last rule also hides up to two comparisons after someone opens a new card. We accept
that, as [0011](0011-overview-and-coverage.md#change) does for net worth, because a missing
number is better than a false alarm.

Since [RKI-252](https://linear.app/rkive15/issue/RKI-252) the comparison also has the income of
the period before and the change of what was kept. Income follows the same rule for accounts that
begin late, apart from spending: an account that only pays out says nothing about pay. The two are
null when the income can't be compared.

## Accounts that begin within a period

Each period names the accounts (`late`) whose first row is more than a week into it, when they have
income or spending there. What they did before that day is not known, so neither is what was kept.
The website then shows what is recorded, without a difference, a percentage or a comparison. For a
finished month the [recap](0052-monthly-review.md) knows more and decides, also for the quarter and the
year that it is in, and nothing is compared with a month that it calls incomplete. It is the same week as
above, and the same price: a new card leaves its first month, quarter and year without them.

## Vendors

A vendor is a merchant name without letter case, punctuation, and words that look like a
store or reference number, as in [0037](0037-keyword-rules.md). "Grocer #1034" and "Grocer
#2210" are one. It is shown as its newest transaction writes it. All checks can end up as
one vendor. Its transactions are listed below it, so nothing is hidden.

## Top merchants

Since [RKI-251](https://linear.app/rkive15/issue/RKI-251) Spending also ranks merchants over all
categories. It adds no rule about money. The rows are those of the period's spending, grouped as
above, so transfers are out and refunds lower a merchant.

- A merchant whose refunds are as large as its purchases is not ranked.
- What names nobody is left out, by the same list of words as in [0053](0053-what-changed.md): checks,
  cash, payments to a card that isn't linked, and rows without a name. The ranking is therefore no
  list of all spending, and says no share of it.
- A name is what all of its texts begin with. References that differ are left out first, because a bank
  can write one before the name. A word such as “CAFE12” can be either, so where such words differ
  nobody is named, and the merchant is left out.
- The amount and the count are of every transaction in the period. As with vendors, the newest 50 are
  listed. When some are not listed or money came back, the page says “transactions” and not “payments”.
- It is asked for when the period is shown, and fails on its own.

## Rollback

There is no migration. Deploy the older website first, then the older API. The website works with an
API that has no `late` and no earlier income: it then compares spending, and income only for the
months that have a recap. Where the API has no merchants yet, the website leaves that list out.
