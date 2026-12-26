# 0034 · A bank's account that was typed in before

Proposed for [RKI-130](https://linear.app/rkive15/issue/RKI-130). Someone types in an
account, and later links the bank that has it. Until now both counted until the owner
archived one of them by hand, and in the evening in New York one day counted both even
then. Now the app asks, and counts the money once.

The owner chose the rules on 2026-12-26: the bank's account takes over, and the two stay
apart instead of becoming one, so net worth shows no change across the switch.

## The question

It is the question about a possible copy ([0021](0021-linking-a-bank.md)), with the same
endpoints, table and screen. `may_be` can now also name typed-in accounts. An account that
a bank lists as new may be a typed-in one if all of these hold:

- They have the same currency, and both are an asset or both a debt.
- They have the same type or the same name. Upper and lower case and extra spaces do not
  matter.
- The typed-in one is not archived.
- No bank's account continues it yet.

A question that is open stays, also if the owner renames or archives the typed-in account
meanwhile. Without it, the bank's account would be added and the money could count twice.

A typed-in account has no last digits and often a name of the owner's own, so nothing here
is certain, and the app never decides alone. Until the answer, the bank's account counts in
no total and the typed-in one goes on counting.

## What an answer does

**Another account:** the bank's account is added, and both count.

**The same account:** the bank's account is added with an ID of its own, and the typed-in one
is archived. No row moves. Which one counts is worked out for each day:

| What | The typed-in account counts | The bank's account counts |
| --- | --- | --- |
| Net worth | Before the day of the bank's first known balance | From that day |
| Transactions | Before the day of the bank's first posted one | All of them |

So no day counts both or neither, whatever the time of the answer or the time zone. The time
in `archived_at` does not matter for such an account. Until the bank's first balance arrives,
the typed-in one still counts. Uploaded rows that the bank's history replaces are not listed
either, and an answer about a transfer with one of them waits without a warning. If older
history arrives later, more of them give way.

For cash flow the two are one account: its months run from the first uploaded row to the
bank's last, and no transfer is found between them. For net worth they are two, so by the
rule of [0011](0011-overview-and-coverage.md#change) every change across the switch is null.
A typed balance and the bank's can differ, and the difference is neither a gain nor a loss.

A typed-in account goes on as one bank's account only, also after that bank is disconnected.
Other questions that could only mean this one, also at other banks, are settled as other
accounts, and those banks are updated too.

**An answer can change,** as in 0021. Between a typed-in account and another account it holds
at once and needs no worker, because nothing moves. The typed-in account is open again unless
the owner had archived it by hand. To tell the two apart, an answer archives with its own
time, which a later change keeps. From a typed-in account to an old account of the
bank, the first part holds at once and the worker does the rest. The other way takes two
changes: first to another account, then to the typed-in one.

## How it is stored

There is no new column. An answer that names a typed-in account leaves an account whose ID is
that of the question. An answer that names an old account of the bank leaves none. So a
question with an answer and an account of its own ID says which typed-in account that one
continues. `database.balances.continued_accounts` reads this, and
`database.ledger.counts` leaves out the uploaded rows. Both are worked out for each request,
because the worker may not change uploaded rows, and an undone answer then needs no repair.
`continued_by` in `GET /v1/accounts` tells the page.

The [activity log](0031-activity-log.md) has the answer. Archiving is part of it and has no
event of its own.

## Known gaps

- **Categories, left-out transactions and answers about transfers** that the owner gave for
  uploaded rows do not go over to the bank's rows. They return if the answer changes.
- **A row at the edge** can count twice, or not at all, if the file and the bank date it on
  different sides of the bank's first day.
- **A typed-in account with another type and another name** is not recognized. The owner can
  archive it by hand, as before.
- **Only an account that a bank lists as new raises the question.** An account that is typed
  in afterwards, or a bank that was linked before this version, does not.
- **An answer is final** once the bank is disconnected or gives the account yet another ID.
  The typed-in account then stays archived.
- **A bank that is disconnected before its first balance** leaves the typed-in account
  counting, although it is archived. If that bank is linked again, nothing is asked and both
  count. The owner then archives the first link's empty account, which ends both in net
  worth, and undoes the uploads that the new link has too.

## Rollout and rollback

No migration and no new grant. Deploy the API first, then the worker and the website. An
older worker or website works with the new API meanwhile, but the older website explains the
question as a new ID, and does not show that the typed-in account was archived until it is
loaded again.

**To go back,** deploy the older API and resume every bank with an open question, which drops
the question and adds the account. Until then, "the same" about a typed-in account fails
there and stores nothing. Answers that were given stay stored but have no effect: the typed-in
account counts until the day it was archived, and its uploaded rows count beside the bank's
again.
