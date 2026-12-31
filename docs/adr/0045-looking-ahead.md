# 0045 · Next month's estimate and what was saved

For [RKI-196](https://linear.app/rkive15/issue/RKI-196). The owner wants to know what next month
will probably cost, and how much of the last one was saved. The code is
`financial_core.looking_ahead`. What is left of this month is another question, for the
[monthly plan](0058-monthly-plan.md).

## The money rule

The owner approved both parts on 2026-12-27:

- **Next month** is the recurring payments that are due, plus a usual month of the rest.
- **Saved** is income minus spending. It counts wherever the money is now: it "remained in cash
  or moved to investments/saving accounts".

[0007](0007-cash-flow-and-transfers.md) decides what is income and spending, so the saved month
agrees with its cash flow. The estimate is never part of income, spending or net worth.

## Next month

A payment is in one of the two parts, never in both.

| Payment | Part |
| --- | --- |
| Recurring, and due next month ([0044](0044-recurring-payments.md)) | Recurring, with its expected amount each time it is due |
| Recurring, but not due, such as a yearly one | None |
| Recurring, and it has stopped | None, however long ago that was |
| With a schedule that the owner set ([0048](0048-bill-schedules.md)) | Recurring when it is due next month, otherwise none, also without news from its account |
| Dropped by the owner from the recurring ones | The rest |
| From an account without news for 62 days | The rest, because nothing is said about what is due |
| Any other | The rest |

The rest is added up for each month. Its usual month is the rule of
[0043](0043-alerts.md#the-usual-month): the middle amount of the last six full months, and at
least three. It is not the sum of the usual months of each category, which would leave out every
category that comes up less than every second month.

A month is not full when an account has its first row more than a week into it, and was spent from
in that month, in the one before today's or in today's. Its earlier spending is not known. Months
before anything was spent are not full either. Only the last 24 months are looked at.

Until there are three, there is no estimate. The answer says how many there are, and in which
month there will be enough. Today's month will be one of them, unless an account began too late
in it.

## Saved

It is about the month before today's. There is no answer when it had no transactions, or when an
account that is used in it or since began more than a week into it.

- A month that cost more than it brought in has nothing saved. The answer has the difference,
  and says nothing about where money went.
- **Moved** is what went from checking and cash accounts to savings and investment accounts, less
  what came back. It counts on the day it left or reached cash.
- A transfer to an account outside aadaa counts only when the bank's own category says that it is
  for savings or investments. The same goes for one that came back from there. The codes are
  `TRANSFER_OUT_SAVINGS`, `TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS` and the two for
  `TRANSFER_IN`.
- When both sides are in aadaa, the accounts decide and not the code.
- A transfer that the owner [left out](0019-leaving-transactions-out.md) does not count.
- **Where it shows.** Forecast looks ahead only, so since
  [RKI-253](https://linear.app/rkive15/issue/RKI-253) it leaves this out. What a month kept is in
  its [recap](0052-monthly-review.md).
- **In cash** is the rest, so the two always add up to what was saved. Either can be below zero:
  cash, when more was moved than the month had left, and moved, when more came back than went.

## Limits

- What is taken from pay before it arrives, such as a 401k, can't be seen. It is neither income
  nor saved.
- Interest that is paid into a savings account, and purchases paid from one, count as if they were
  in cash. So does what a savings account pays to a card or a loan.
- A transfer that waits for the owner's answer counts as moved only if the bank's category says so.
- A new card that is used hides the estimate until three full months have it, even if it really is
  new. Nothing tells that apart from a bank that sends only the last weeks.
- With only a card in aadaa, there is no income, so nothing seems saved.
- An account that stopped sending counts as zero since then.
- Transactions of the last days of a month can arrive in the next, and change what was saved.
- A payment that was paid back in a later month lowers the rest there.
- The estimate knows nothing about seasons, or about a price that will change.
- Months are those of UTC, as in [0041](0041-cash-flow-breakdown.md).

## What the estimate is made of

Added for [RKI-210](https://linear.app/rkive15/issue/RKI-210). The rule above is unchanged; the
answer now shows what it added up.

- Every time a recurring payment is due next month, with the amount that was counted. A weekly one
  is there several times.
- The full months that the rest comes from, each with its amount, its categories and how many
  transactions make it up. The one or two in the middle are marked. A month's amount can be below
  zero when refunds are more than purchases; the usual month is never below zero.
- The transactions of one of those months, read when asked for.

The website shows these only when they add up to the figures: the due payments to the recurring
part, a month's categories to its amount, the middle months to the rest, and both parts to the
estimate. The month's transactions have to add up to it too, so a change since the estimate was
read is said instead of shown.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/looking-ahead` | The estimate with its two parts and what they are made of, the full months there are, and what was saved |
| `GET /v1/looking-ahead/months/{month}` | The owner's transactions behind one month of the rest; 404 for a month that the estimate doesn't use |
| `GET /v1/demo/looking-ahead` | The same for the synthetic owner on the last day of the sample |
| `GET /v1/demo/looking-ahead/months/{month}` | The same for one month |

Nothing is stored, and no migration is needed. The answer is worked out each time it is read. The
demo has no codes from a bank, so only transfers between its own accounts count as moved.

## Rollout and rollback

Deploy the API, after 0028 has been applied for [0044](0044-recurring-payments.md). To go back,
deploy the older one. With an API that doesn't send what the estimate is made of, the website keeps
the summary and says that details are unavailable.
