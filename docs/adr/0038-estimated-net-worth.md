# 0038 · Net worth before a bank's first balance

Proposed for [RKI-188](https://linear.app/rkive15/issue/RKI-188). A bank sends up to 24
months of transactions but only today's balance. So the overview of someone who has just
linked a bank had one day of net worth. Now the days before are worked out from the
transactions, and drawn with a dashed line.

The owner asked for this on 2026-12-27 and chose it from a mock-up. The code is
`financial_core.estimates`.

## The rule

Take the first balance that the bank reported for an account, and go back one day at a time.
What came in on a day was not there the day before, and what went out was:

| Account | The balance the day before |
| --- | --- |
| Checking, savings | The balance, minus money in, plus money out |
| Credit card (what is owed) | What is owed, minus purchases, plus payments and refunds |

The first balance includes what posted on its own day. The estimate goes back to the end of
the day of the account's first transaction, and not further.

- **A known balance always wins,** whether a bank reported it or the owner typed it in. A bank's
  account that continues a typed-in one ([0034](0034-typed-in-accounts-at-a-bank.md)) is
  estimated only on days for which nothing was typed in, and the two never both count. No
  change is given across a switch between them.
- **A transaction that the owner left out counts here.** It moved money, whatever it means
  for spending ([0019](0019-leaving-transactions-out.md)).
- **Pending, removed and replaced transactions are not used.** Neither are uploaded files.
  They belong to typed-in accounts, which have no estimate, so a row can't count twice.
- **Only USD, as in every total,** and only checking, savings and cards from a bank.
  Investments are never estimated, because their value changes without a transaction. Loans
  aren't either, because their interest is not in the transactions.

## When investments would start in the middle

An account without an estimate has no balance on the early days. If it started to count
later, the hills would jump by its value. So when such an account counts on the last day,
the estimated history leaves it out on **every** day, also on those with a balance. Then it
covers cash, checking, savings and cards only, is called **cash minus cards**, and names
what it left out. An account that is known since before the first estimated day does not
cause this.

The headline stays the net worth of the last day, with everything in it. Cash minus cards is
another figure than that, so the hills don't show it by themselves
([RKI-209](https://linear.app/rkive15/issue/RKI-209)). They show the net worth of the
reported balances, cut where another account starts, and a button draws cash minus cards
under its own name. So someone whose investments have no past sees a short history of net
worth at first. Once every day of the chosen period has reported balances, there is no
estimate and no button. In the period of one year that takes up to a year. We chose this over
adding the investments on the day they start, because that would draw their whole value as a
step and flatten everything before it.

## Accounts that start on different days

One bank can send 24 months and another 90 days. Every total compares only days with the
same accounts, as in [0011](0011-overview-and-coverage.md#change). The change of the period
is measured from the first day that has the same accounts as the last, and says which day
that is. Where an account starts, the hills have a cut instead of a line.

An account that is archived by the last day is left out of the estimate on every day. It can
be an earlier link to one that is open now, and then both would count. Its money can
therefore seem to arrive in another account. We accept that a total misses money over one
that counts it twice.

## What the API sends

`GET /v1/overview` has a new field, `estimated_history`. It is null when no day of the range
needs an estimate, and always in the demo. Every other field still speaks of known balances
only, so nothing changes for a reader that ignores the new one. The field has the same
periods as `history`, and each point and each change says if it is `estimated`. A change is
estimated as soon as one of its two days is.

Nothing is stored. The estimate is worked out for each request, so it is corrected as soon
as a transaction is.

## What can be wrong

- **One missing transaction makes every earlier day wrong** by its amount. The page says so
  behind the count of included accounts. A transaction that [could not be saved](0016-transaction-sync.md#gaps)
  also marks the account's days as partial.
- **A transaction that posts on the day of the first balance, but after the bank was read,**
  is taken off although that balance did not have it. The next balance is right.
- **Some banks count pending purchases** in what is owed on a card. The days before are then
  too high by those.
- **The bank decides how far back it goes.** Capital One gives
  [90 days](https://support.plaid.com/hc/en-us/articles/25349321999511-Why-am-I-not-getting-the-full-transaction-history-for-Capital-One-accounts).

## Rollout and rollback

No migration and no new grant. The API and the website can be deployed in either order: an
older website ignores the field, and the new one shows what it did before without it. To go
back, revert the change and regenerate the API client.
