# 0052 · A short review of each finished month

For [RKI-226](https://linear.app/rkive15/issue/RKI-226). Trends sums up a month once it is over: what
came in, what was spent, what was kept, how net worth changed and about what the cards earned. The
code is `financial_core.recap`. The screen is the recap below a finished month in
[Cash flow](../design.md#trends). It was a tab of its own, Review, until
[RKI-252](https://linear.app/rkive15/issue/RKI-252). The rules did not change.

Nothing is sent and nothing is stored. Each read works it out again, so a correction or a late row
changes the month that it belongs to.

## No new money rule

- **Income and spending** are those of [Cash flow](0007-cash-flow-and-transfers.md).
- **Kept** is income minus spending, as Saved in [0045](0045-looking-ahead.md#saved). A month that
  cost more has a shortfall and no percentage. Neither has a month without income.
- **Net worth change** is from the last day of the month before to the last day of this one, by the
  rule of [0011](0011-overview-and-coverage.md#change): only with balances of the same accounts on
  both days. It uses reported balances, never the [estimates](0038-estimated-net-worth.md). It is on
  its own line with its own dates, and is never called kept or saved.
- **Card rewards** are the estimate of [0047](0047-card-rewards.md). A month is what the year's
  estimate grew by in it, so the months add up to the year. A refund can make one negative.

## When a month is known

A month is listed once it is over in UTC and has a transaction in USD. The last twelve are.

What was kept is left out when an account isn't known from the start of the month to its end. The
page names the account and still shows the income and spending that are known.

- **The start.** An account that was used in the month or the next one began more than a week into
  it. This is the rule of 0045.
- **The end.** A linked account was last known before the month was over. Its last day is that of
  its bank's last answer, or of the last balance or transaction when that answer had no newer one.
  This counts for every linked account that was ever used, so a card whose bank went quiet never
  looks like saving. When a bank has newer balances of its other accounts, it stopped listing this
  one. Such an account is waited for six months, because the owner can't archive it while the bank
  is connected.
- The same goes for a linked checking account or card without income or spending so far, once its
  bank has gone quiet. One whose bank never answered counts from the day on which it was linked.
- An upload or a typed-in account has to have a row in the last week of the month, or later. It
  counts when it was used in the month, the next one or one of the six before it. A checking account
  or card also has to have a row in the month itself, because its file can have been forgotten.
- **Card payments.** A payment from before the first transaction of the linked card that it names.
  The bank sent less history of the card, so what the payment was for is missing, here and in the
  month before.
- **Between.** The file of a typed-in account ended before the last week of the month, and the bank's
  account that goes on with it began after the first, more than a week later. When the bank
  has sent nothing, it is waited for six months, or until the account is closed.
- A closed account is known, from the day on which it was closed. One whose bank went quiet or was
  disconnected, or whose file ended, more than a week before that still leaves the time in between unknown, because
  closing it doesn't show that it was unused.

When a bank transaction that could not be saved may be missing, the amounts stay, the page says that
they can be wrong, and there is no percentage. The same goes for a month with transactions in another
currency, which are not counted.

There is no percentage either while transactions of the month are pending, need a category or an
answer about a transfer, or paid a card that isn't linked and has no
[answer](0042-unlinked-cards.md) yet. They are in no total, and the page says that the amounts can
change. The same goes for every month while an account is left out because it may be a copy. Another
transfer with only one side here is in no total either. That doesn't change the percentage, and the
page lists them behind a count.

The month before is compared only when both are known this way and follow each other. While
something of the earlier month is still open, the page says that the comparison can change. The
oldest of the twelve is not compared.

## Limits of this

- A month before the last twelve has no recap. Only an account that begins within it leaves open
  what was kept, so a gap that its recap would have named is not said any more.
- An uploaded or typed-in account that is no longer used leaves up to six months after its last row
  unknown, until the month after it is archived.
- A bank's account that is no longer used leaves every month after its bank's last answer unknown,
  until the month after it is archived, or for six months if its bank still answers.
- Plaid dates each balance of an Apple Card by itself, and those of other banks by its last reading
  of the bank. If that date stands still while the card isn't used, the card looks unknown until its
  next transaction. That hides an amount rather than overstating it.
- A month can take until the second day of the next one, because a bank's answer can be a day old.
- An older balance counts until a newer one comes, so the change can miss what happened since. The
  recap gives the date of the oldest balance behind either day. An account without a balance on
  either day, or in another currency, is left out, and the change is marked as partial.
- Net worth also changes with prices, and with money that is not in Cash flow. It is not explained
  here. The row opens Overview, the only page with its history.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/recaps` | The last twelve finished months with transactions, the newest first |
| `GET /v1/demo/recaps` | The same for the synthetic owner, on the day after the sample ends |

Neither takes anything, so no address has private detail. All months come at once, because a click on
an arrow should not wait.

## Rollout and rollback

There is no migration. Deploy the API, then the website. With an older API, the recap says that it
could not load, and the rest of Cash flow works. To roll back, deploy the older website, then the
older API.
