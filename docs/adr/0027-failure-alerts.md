# 0027 · Failure alerts and replay

Proposed for [RKI-14](https://linear.app/rkive15/issue/RKI-14). The steps are in
[Alerts](../alerts.md). It has run in the private environment since 2026-12-25.

## Decision

**Google's own logs, metrics and emails are enough.** The ticket names Sentry and
OpenTelemetry. Sentry would be one more company that receives errors, and an error can
quote a transaction. OpenTelemetry pays off when several systems have to be followed
together. Here one worker writes one line for each update, and Cloud Run counts requests by
itself. Both can still be added when there are more people than the owner.

**Four alerts,** besides the one for [backups](0024-backups.md):

| Alert | Reads | Catches |
| --- | --- | --- |
| Bank updates have stopped | Cloud Run's count of successful requests to the worker | The timer, the worker, the queue or the database is down |
| A bank update failed | Error lines and `5xx` answers of the worker | A long outage of a bank, a used-up retry budget, a request that Plaid refuses, our own bugs, killed runs |
| An API error | The same for every other service | A failed request, a crash, an event that could not be stored |
| A browser error | The API's lines about reports from browsers | A page that stops working for someone |

The first one is needed because a worker that never runs writes no error. The sweep is the
only dispatcher ([0018](0018-bank-events-and-jobs.md)), so nothing else succeeds when it
stops.

**An outage raises the alarm at the fifth failure in a row** (`TROUBLE_AFTER`), after about
17 hours. Most outages end sooner, and nobody can do anything about them. It is still
before a bank balance counts as stale after two days. Our own errors raise it at once,
because only we can fix them. So does an answer that says Plaid refused the request, such as
with wrong keys. A bank that asks for a new sign-in raises nothing, because
the app tells its owner. Investments that do not arrive follow the same rules, counted by
themselves as in [0025](0025-brokerage-holdings.md). An investment account that the bank no
longer lists raises nothing, because only its owner can say why, and the page shows it.

**No error text is logged.** A database error can quote a whole row. Hosted services
therefore write only the type of an error and the places in the code, also for errors
outside a request. Of a message from another library, only its place is written. Before the
app is loaded, Python's own output still applies, and no bank data exists yet. An error
from Plaid also keeps Plaid's code for it, such as `INSTITUTION_DOWN`, and only if it has the
shape of a code ([RKI-153](https://linear.app/rkive15/issue/RKI-153)). The emails
hold fixed sentences, and no label is copied from a log line. A log line can hold the
random IDs of a job, a connection or an owner, and Plaid's ID of a linked bank. Cloud Run's
own line for a request holds its address, and so what someone searched for among their
transactions ([0022](0022-export-and-deletion.md)).

**Browsers report errors to our own API** ([RKI-142](https://linear.app/rkive15/issue/RKI-142)).
An error on a page was reported nowhere. A report holds the page's name, the type of the
error and up to ten places in the published code. The page's name and the type come from
fixed lists, and a place is a file name of 13 characters with two numbers. The API refuses
anything else, so neither the text of an error nor an address gets through. The line names
no person, because it is there to find mistakes and not to watch someone, and because one
person's lines could not be deleted from Google's log. Only someone who is signed in can
send a report, 20 an hour, and nothing is written to the database.

These lines are warnings with an alert of their own. As errors, they would use up the one
email in 12 hours about failed requests. The website publishes its source maps, which name
the place in our code. The code is public anyway.

**Slow requests raise no alert.** Cloud Run measures every request, and one command lists
the slowest of each endpoint. An alert on them would mostly report that the API had to
start after a quiet time.

**Replay is the retry button.** `resume` from [0021](0021-linking-a-bank.md) starts a paused
connection again, and a test proves that it completes after every retry was used up. It is
safe because transactions and the cursor are saved in one transaction
([0016](0016-transaction-sync.md)). There is no command for an administrator, which would
have to act for other owners.

**Turning updates off does not mute the first alert.** Deletions wait while the worker is
off, so a daily reminder is right.

## What was measured

On 2026-12-24, on a local computer with a stand-in for the bank:

| Test | Result |
| --- | --- |
| Outage of a week | No error line for four failures, then one for each. The line names the connection and the last success, and nothing from the bank |
| Our own bug after each save, until every retry is used up | No transaction or cursor kept, the connection is paused. Balances are saved first and stay, as [0017](0017-balance-snapshots.md) decided |
| Fix it, choose Try again twice, then deliver every old task again | Each transaction is there once, and the late tasks change nothing |
| Restore into an empty database | Measured in [0024](0024-backups.md#what-was-measured) |

On 2026-12-25, in the private environment: every email arrived, for made-up errors and for
updates that were turned off. The one about a failed update was read in full and shows no
amount, bank or name. The first hosted copy was restored on a computer
([0024](0024-backups.md#what-was-measured)). No real outage has happened yet.

## Recovery targets

The ticket asks which are justified before the beta. We recommend, and the owner can
change:

- **Lose at most a day.** Banks send their data again, so only entries made by hand since
  the last nightly copy are lost.
- **Be back within a day.** The restore takes seconds. The rest is noticing the email and
  following the guide. A balance is a day old anyway.

## Cost

Checked on 2026-12-24. Logs are free up to
[50 GB a month](https://cloud.google.com/products/observability/pricing) for each project,
and Cloud Run's metrics are free. Google plans to charge for alerts from September 2027 at
the earliest, USD 0.35 a month for each metric that an alert reads. Only the first alert
reads one.

## Consequences

- At most one email in 12 hours is sent about errors, so a second problem can hide behind
  the first. The guide lists all errors.
- Someone who sends many forged webhooks can cause an error email, because the receiver
  answers `503` when it cannot look up a key.
- Someone who is signed in can send made-up reports, and so cause one wrong email in 12
  hours. The limit is counted in memory, so it starts over when the API restarts.
- An error before the sign-in is finished, on the homepage or on the demo is not reported.
- If a repeated task ends a revocation just before another run needs the token, one error
  email can be wrong. The job itself is recorded correctly.

## Rollback

There is no migration. Delete the four alerts in Google's console. Reverting the change
brings back the plain log lines.
