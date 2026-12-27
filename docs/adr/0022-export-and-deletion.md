# 0022 · Disconnecting a bank, exporting data and deleting an account

For [RKI-20](https://linear.app/rkive15/issue/RKI-20). Two decisions are the owner's,
made on 2026-12-24: a deletion starts at once with no waiting period and leaves only a
small record, and the background worker carries it out.

| The person wants to | Request | What happens |
| --- | --- | --- |
| Stop sharing one bank | `DELETE /v1/connections/{id}` | No more syncs from this moment. Accounts and history stay |
| Take their data with them | `POST /v1/me/export` | A ZIP file of CSV files. We keep no copy |
| Use a list of transactions elsewhere | `POST /v1/transactions/download` | One CSV or JSON file of the filtered list. We keep no copy |
| Leave | `DELETE /v1/me` | Access ends at once. Financial data and the sign-in are gone within minutes, the bank connection within about a week, or once [a key that failed](0021-linking-a-bank.md#protecting-the-tokens), at Google or for Plaid, works again |

## A new code for each action

[0004](0004-verified-sessions.md) asks for fresh authentication and left the time limit
open. We chose five minutes and no reuse:

1. `POST /v1/me/confirmations` names the action, and the bank if there is one.
2. The browser verifies a new authenticator code with Supabase and gets a new token.
3. The action is called with that token and the confirmation's ID.

The token's `amr` claim says when the session last entered a code. Supabase [moves that
time forward](https://github.com/supabase/auth/blob/master/internal/models/amr.go) at each
verification and keeps it when a token is only refreshed. The code must have been entered
after step 1, in the same session, so an earlier one does not count. A confirmation and a
code each work once. A used confirmation stays as the audit record.

Supabase reports whole seconds, so a code entered in the same second as step 1, just
before it, would count.

**The authenticator must be older than the session.** Supabase lets any full session add
one and then accepts its codes, so whoever stole a session could confirm a deletion with
their own app. Supabase stores which authenticator a session used last, and the API
refuses one that was added after that session began. Its owner signs in again, which needs
the email code. The API refuses [sessions that did not begin with that
code](0004-verified-sessions.md) for everything. [0015](0015-browser-sign-in.md) lists the Supabase
settings this relies on.

Adding a [passkey](0036-passkeys.md) needs such a code too, and a session that began with one
can enter it.

Two thieves are not stopped: one who also reads the email, and one who shares a live
session during the minutes in which its owner enters a code there.

## Disconnecting

The connection becomes `disconnecting`, and its consent
([0021](0021-linking-a-bank.md)) gets the time of the withdrawal, in the same transaction
as the request. Repairing or resuming it is refused from then on. Any refresh that was
planned or queued becomes the revocation, and one that is running can no longer store
anything. The worker then asks the provider to end access:

| Result | Connection | The API reports |
| --- | --- | --- |
| Confirmed, or access had already ended | `disconnected` | `confirmed` |
| Failed | Stays `disconnecting`. Repeated for about a week, on the schedule in [0017](0017-balance-snapshots.md) | `pending` |
| Failed 11 times | `disconnected` | `unconfirmed`, so that we can suggest removing access at the bank too |

The bank's token is deleted in both cases that end as `disconnected`. While its key at
Google [cannot be used](0021-linking-a-bank.md#protecting-the-tokens), it stays
`disconnecting` for longer, and also while Plaid does not accept our keys. After a week of failures the bank may still list our access,
but nobody can use it any more, us included.

**History stays**, which answers the ticket's design question. People often leave a bank
and still want last year's spending. The last balance keeps counting, with the warning for
old balances. Archiving the account takes it out of the totals, and is now allowed for a
bank's account once the bank is disconnected. Otherwise, linking the same bank again would
count its money twice, and the API warns about that until the old account is archived. To
remove the history as well, delete the account with us.

## The export

One CSV file for each kind of record, plus a short explanation. It reads through the
private login, so row security limits it to its owner.

- **Not included:** the bank's token, the cursor and the provider's ID of a connection,
  session IDs, raw uploads that wait for a decision, and our records of background work.
  `database.export` names each with its reason. A test fails if a new table is in neither
  list, and a new column is exported unless it is named there.
- **Formulas:** a spreadsheet can run a cell that starts with `=`, `+`, `-` or `@`, and a
  merchant's name comes from outside. Such text gets an apostrophe in front, as
  [OWASP](https://owasp.org/www-community/attacks/CSV_Injection) recommends, and also after
  a semicolon or line break inside it. Numbers are written by us and keep their minus
  sign, so sums still work.

The answer is the file itself, not a job. A stored export would be one more copy to
protect and delete.

### Very long histories

The web app waits 30 seconds for this answer and for the [one
list](#one-list-of-transactions), and 10 for any other. The API's host also
stops at 30. Rows are read in batches and compressed as they come, because holding them
all would have stopped the hosted API, which has 512 MiB, for everyone. Measured on one
core of a development machine, with a local database and made-up transactions:

| Transactions | Time | File | Memory before | Memory now |
| --- | --- | --- | --- | --- |
| 20,000 | 0.7 s | 1.2 MB | 137 MB | 108 MB |
| 100,000 | 3.0 s | 5.9 MB | 302 MB | 112 MB |
| 200,000 | 6.3 s | 11.8 MB | 500 MB | 119 MB |
| 500,000 | 14.8 s | 29.4 MB | 1,093 MB | 136 MB |

The program takes 102 MB before it starts, and now adds little more than the file itself.
So about 200,000 transactions fit before, limited by memory, and 400,000 to 500,000 fit
now on that machine, depending on their text. Then the file reaches the
[32 MiB](https://docs.cloud.google.com/run/quotas) that Cloud Run allows for one answer.

**The hosted API is slower.** On 2026-12-24 an export of 20,000 made-up transactions took
3.7 seconds there, measured once from the owner's computer, for a file of 0.7 MB. If time
grows evenly, the 30 seconds are reached near 160,000 transactions, long before the 32 MiB.
That is an estimate from one measurement, so measure a larger export before relying on it.

An export over a limit ends with a message that no file could be made, and a new code does
not help. The web app also refuses a file without the closing record of a ZIP, so one that
was cut off is never saved.

## One list of transactions

The ZIP is for keeping everything. It has many files that refer to each other by ID, and its
transactions include replaced ones. For a spreadsheet or another program, Transactions has a
**Download** button ([RKI-112](https://linear.app/rkive15/issue/RKI-112)). It saves what the
current filters show, on all pages of the list and in the same order.

- **Each row stands alone:** `date`, `account` (its name), `merchant`, `amount`, `currency`,
  `category` (the one in effect), `status` and `left_out_of_totals`, which is the reason or
  empty. Money in is positive and money out is negative.
- **CSV or JSON.** Amounts are exact, and text in JSON, because a program may round a number.
  CSV cells are made safe for a spreadsheet like those in the ZIP. JSON has the original text.
- **The filters are sent in the body.** Servers keep a record of addresses. The list itself
  still has its filters there, see [what is left](#what-is-left).
- **It needs a new code, as the export does.** It can hold the whole history, so a session
  that someone else took over should not be enough. It uses the same confirmation, `export`,
  so that no migration is needed. A code for one works for the other, but only once.
- **The answer is JSON with the file as text.** One that was cut off cannot be read, so it is
  never saved. The answer also says how many transactions the file has, and so does the page.
- **A CSV can be uploaded again** into a manual account, with the same dates, amounts and
  merchants. Reading a file removes the apostrophe that made a merchant's name safe
  ([0014](0014-csv-imports.md)). A name that had its own apostrophe before a formula sign,
  as in `'=x`, loses it, because both are written the same. An upload has its own limits, such as 5,000 rows, takes one
  account and counts a pending transaction as posted.

It loads the ledger once, like a page of the list. On a development machine 100,000 made-up
transactions took 3 seconds. The hosted limits for [very long
histories](#very-long-histories) apply here too. The demo does not have it, and there are
no links for other apps and no scheduled downloads.

## Deleting an account

The request adds a row to `erasures` and withdraws consent for every bank. From then on,
each request gets 401, even with a valid Supabase session. The next sweep of the worker:

1. deletes all financial data, answers, imports, confirmations, the
   [activity log](0031-activity-log.md) and the [opened pages](0032-usage.md), and the
   sign-in with its email address, in one transaction
2. keeps only the bank connections and their tokens until each provider has confirmed, or
   the week of retries is over. Without them we could not ask the bank to end access.
   Days on which the key for the tokens failed do not count
3. deletes those, the jobs and the owner, and marks the record as complete.

A failure at any point changes nothing, and the next sweep starts again. It does not hold
up other owners or the end of access at the bank. If someone asks for the deletion while
they are linking a bank, that link either counts as one of the connections above or is
refused and removed at Plaid.

### What is left

| What | For how long |
| --- | --- |
| `erasures`: the owner's random ID and three times. No name, email, bank or amount | Kept. Nothing here leads from the ID to a person |
| Log lines with the same ID, and Plaid's ID of a connection whose end was never confirmed, so that an administrator can still close it | Until the log expires, [30 days](https://docs.cloud.google.com/logging/quotas) by default |
| [Totals](0032-usage.md#how-long) of how often each page was opened on a day, and by how many people | Kept. They have no ID |
| What the account [cost](0033-costs.md#a-month-that-is-over) in each month, added up with other deleted ones | Kept. It has no ID |
| Our nightly copies, which only the owner of the app can open | Up to 7 days ([0024](0024-backups.md)) |
| Supabase's own [sign-in log](https://supabase.com/docs/guides/auth/audit-logs), with user IDs, email addresses and some IP addresses | Until it expires. Turn off **Write audit logs to the database**, because that copy never does |
| The emails we sent, in the **Sent** folder of the aadaa Gmail account, with the email address | Until the owner of the app [deletes them](../private-environment.md#sign-in-emails) |
| What Plaid keeps under [its own rules](https://plaid.com/legal/#end-user-privacy-policy). It knows our random ID, which we send when a bank is linked | Plaid decides |
| Requests in the host's logs, which can hold a search text | Until those logs expire |

Say in the app that backups keep a copy for up to 7 days. The [privacy policy](../../apps/web/app/privacy/policy.tsx) repeats these limits, so change both together.

### After restoring a backup

This is step 5 of [the restore](../backups.md#restore-for-real), which has the statements.

A backup can bring back someone who was deleted after it was made, and reopen a bank that
was disconnected. Stop the worker and keep people signed out until this is done:

1. In the database that is being replaced, note every `owner_id` in `erasures`, and the
   `id` in `provider_connections` where `withdrawn_at` is set. If it is lost, take them
   from the worker's log lines `Erased owner` and `Consent withdrawn for connection`.
   They miss requests from the last minutes.
2. Run `make db-after-restore ENV_FILE=... OWNERS="ID ID" CONNECTIONS="ID ID"`. It also
   finds deletions inside the backup that were not finished.
3. Start the worker. Check that every row in `erasures` has `completed_at` and that no
   connection is `disconnecting`.

## Access

| Login | New access |
| --- | --- |
| `finance_private` | Ask for a deletion, add and use confirmations, withdraw consent. It cannot delete an owner's data or undo a withdrawal |
| `finance_worker` | Delete rows, but only of an owner in `erasures`, where it can add none. A policy on each table enforces this, so any other delete finds no rows. The one exception is moving what a bank reported after an owner changed an answer ([0021](0021-linking-a-bank.md)). A token goes only after its connection has ended |

`finance_sync.owners_with_work` from [0018](0018-bank-events-and-jobs.md) now also returns
the IDs of owners who asked to be deleted. `finance_sync.erase_login` deletes one owner's
sign-in from Supabase's own tables and refuses for anyone who did not ask.

## Not included

- **Showing when a deletion is finished.** The sign-in is gone by then. If the answer to a
  deletion is lost, Settings says that it does not know, and once signed out every app page
  does, but only until it is reloaded. Settings has the export and the deletion, and
  Accounts disconnects a bank and shows when its access has ended. One submitted code runs
  all three steps, so nobody has to hurry.
- **Every detail against real Supabase and Plaid.** On 2026-12-25 the hosted worker deleted
  a test user with two pretend banks. Their data and sign-in were gone, and Plaid refused
  both tokens. On 2026-12-24 `make check-private` confirmed an export on the real project.
  So there a new code moves the time in `amr` and sets `factor_id` in `auth.sessions`, and
  signing in by email is listed as `otp`. Still to check: that deleting a row of
  `auth.users` also deletes its sessions and authenticators, and that Plaid accepts a
  repeated `/item/remove`. The time in `amr` must also never run behind the database's
  clock, because a valid code would then be refused. No run has shown such a case.

## Rollout and rollback

Apply 0012 before deploying this code where people sign in or a sync runs. Private
requests return 503 until then. The demo does not use these tables, so the hosted demo can
stay at an older revision. The private environment got its private login after 0012, so it
needs nothing. If a login is older, or after rolling 0012 back and applying it again, an
administrator removes the logins with the statements below. Then run `make db-worker` and
`database.provision_private` to create them again. Without a worker login, leave out
`finance_worker`, `finance_webhooks`, `finance_sync` and `make db-worker`.

The first statement names the administrator, which is `postgres` on Supabase. It is not a
superuser there, so it can only drop what belongs to roles it is a member of. Write the
name out: `TO CURRENT_USER` crashed Supabase's 17.6 database image in our tests.

```sql
GRANT finance_worker, finance_webhooks, finance_private TO postgres;
DROP SCHEMA finance_sync, finance_auth CASCADE;
DROP OWNED BY finance_worker, finance_webhooks, finance_private;
DROP ROLE finance_worker, finance_webhooks, finance_private;
```

To roll back, stop the worker, run `make db-rollback` at 0012, then revert the change and
run `make setup`. The downgrade stops without changes while a bank is still disconnecting
or any deletion is recorded, because the older code would sync that bank again and forget
the deletion. The older worker keeps working with its login. The downgrade loses the times
of withdrawal and the audit record of confirmed actions.
