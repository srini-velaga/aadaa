# 0011 · Overview, cash flow and their gaps

Proposed for [RKI-45](https://linear.app/rkive15/issue/RKI-45). It puts the rules
from [0002](0002-money-and-ownership.md), [0005](0005-manual-balance-entries.md)
and [0007](0007-cash-flow-and-transfers.md) on a timeline. The code is
`financial_core.overview`.

| Endpoint | Returns |
| --- | --- |
| `GET /v1/overview` | Net worth, assets, debts, change and history |
| `GET /v1/cash-flow` | Income, spending and net by month, and spending by category |
| `GET /v1/demo/overview`, `GET /v1/demo/cash-flow` | The same for the synthetic owner, without sign-in |

All four share `as_of` (when the figures were read), `currency`, `coverage` and
`warnings`. Nothing is stored or cached. A range includes its start and leaves out
its end. Without a range, each opens on the latest data and not on today, and
covers about a year.

## Net worth on a day

Each account counts with its latest shown balance on or before that day. An
archived account counts on the days before the UTC day it was archived. A typed-in account
that turned out to be a bank's counts until the bank's first balance instead
([0034](0034-typed-in-accounts-at-a-bank.md)). Totals are
the known USD subtotal from 0002, returned with the accounts it leaves out.

Assets and debts are split by account type, so an overdraft lowers assets and a
card credit lowers debts. A side is zero only when nothing on it was left out, and
unknown when it has accounts but no known balance.

## Unknown points in the history

A point is null in two cases:

- No balance is known yet.
- An account whose balance was known before now has none. The subtotal without it
  would look like a loss.

An account that never had a known balance does not hide the history. Its points
are marked partial instead, because otherwise one such account would hide every
other. The headline figure still shows the subtotal during a gap, with a warning,
as 0002 requires.

## Change

The baseline is the total on the day before the range starts. The amount is null
unless both totals are known and include the same accounts, so adding or archiving
an account never shows as a gain or a loss. The percentage is also null when the
baseline is zero or negative. This is a change in balances, not an investment
return.

Each entry in the history also has its change from the entry before and its change to
the end of the range, by the same rule. The website cannot work these out, because the
history does not say which accounts each total includes.

Days before a bank's first balance can be estimated from its transactions. They come in a
field of their own, with their own rules ([0038](0038-estimated-net-worth.md)).

## Cash flow

A month without a posted USD row is unknown, not zero. An account covers the months
from its first posted row to its last, because nothing shows that it reported
outside them. A month is partial when it is unknown, has not ended, is not covered
by every account, or has a row that was left out or a transfer to review. A house
or a loan without transactions therefore keeps every month partial. We chose that
over guessing which accounts should have some. An archived account is expected in
the months that began before the UTC day it was archived.

A row that [the owner left out](0019-leaving-transactions-out.md) is their own choice and
not a gap, so it does not make a month partial.

A bank transaction that [could not be saved](0016-transaction-sync.md#gaps) makes its
month partial, and so does an older version of it that is still counted. So does the
other side of its transfer, which can be up to six days away
([0007](0007-cash-flow-and-transfers.md)) and counts as spending or income without it. A
transfer that the owner accepted can be any time away, and is followed too.
With several transfers of the same amount within days of each other, it could also decide
a match up to 18 days away. We accept that risk, because marking so far would make one gap
flag up to three months.

Without a date, or with one before 1900 or in the future, it could belong to any month in
which its account was open. Net worth adds up balances, which the bank reports separately,
so its amounts are not affected. A total that includes such an account is still marked as
partial, because RKI-80 asks that none looks complete. The demo does not read these gaps,
because its database can be older.

The same totals split by category, period and vendor are in
[0041](0041-cash-flow-breakdown.md).

Every row left out is returned with its reason, next to matched transfers and the
pairs waiting for review. Saved transfer answers that no longer fit are listed in a
warning.

## Rollback

There is no migration. Revert the change and regenerate the API client.
