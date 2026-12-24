# 0022 · Disconnecting a bank, exporting data and deleting an account

For [RKI-20](https://linear.app/rkive15/issue/RKI-20). Two decisions are the owner's,
made on 2026-12-24: a deletion starts at once with no waiting period and leaves only a
small record, and the background worker carries it out.

| The person wants to | Request | What happens |
| --- | --- | --- |
| Stop sharing one bank | `DELETE /v1/connections/{id}` | No more syncs from this moment. Accounts and history stay |
| Take their data with them | `POST /v1/me/export` | A ZIP file of CSV files. We keep no copy |
| Leave | `DELETE /v1/me` | Access ends at once. All data is gone within minutes |

## A new code for each action

[0004](0004-verified-sessions.md) asks for fresh authentication and left the time limit
open. We chose five minutes and no reuse:

1. `POST /v1/me/confirmations` names the action, and the bank if there is one.
2. The browser verifies a new authenticator code with Supabase and gets a new token.
3. The action is called with that token and the confirmation's ID.

The token's `amr` claim says when the session last entered a code. Supabase
[moves that time forward](https://github.com/supabase/auth/blob/master/internal/models/amr.go)
at each verification and keeps it when a token is only refreshed. The code must have been
entered after step 1, in the same session, so the one from signing in never counts. A
confirmation and a code each work once. A used confirmation stays as the audit record.

Supabase reports whole seconds, so a code entered in the same second as step 1, just
before it, would count.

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

The bank's token is deleted in both cases that end as `disconnected`. After a week of
failures the bank may still list our access, but nobody can use it any more, us included.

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
  [OWASP](https://owasp.org/www-community/attacks/CSV_Injection) recommends. Numbers are
  written by us and keep their minus sign, so sums still work.

The answer is the file itself, not a job. A stored export would be one more copy to
protect and delete.

## Deleting an account

The request adds a row to `erasures` and withdraws consent for every bank. From then on,
each request gets 401, even with a valid Supabase session. The next sweep of the worker:

1. deletes all financial data, answers, imports and confirmations, and the sign-in with
   its email address, in one transaction
2. keeps only the bank connections and their tokens until each provider has confirmed, or
   the week of retries is over. Without them we could not ask the bank to end access
3. deletes those, the jobs and the owner, and marks the record as complete.

A failure at any point changes nothing, and the next sweep starts again. If someone asks
for the deletion while they are linking a bank, the request waits for that link and then
ends it like the others.

### What is left

| What | For how long |
| --- | --- |
| `erasures`: the owner's random ID and three times. No name, email, bank or amount | Kept. The ID leads to nothing |
| One log line with the same ID | Until the log expires, [30 days](https://docs.cloud.google.com/logging/quotas) by default |
| Database backups | Until they expire, [7 days](https://supabase.com/docs/guides/platform/backups) on Supabase Pro. The Free plan makes none |
| Supabase's own [sign-in log](https://supabase.com/docs/guides/auth/audit-logs), with user IDs and some IP addresses | Until it expires. Turn off **Write audit logs to the database**, because that copy never does |
| Requests in the host's logs, which can hold a search text | Until those logs expire |

Say in the app that backups keep a copy for up to 7 days.

### After restoring a backup

A backup can bring back someone who was deleted after it was made. Before people can sign
in again:

1. Take the IDs from `erasures` in the database that is being replaced. If it is lost,
   take them from the worker's log lines that start with `Erased owner`.
2. Run `make db-erase-again ENV_FILE=... OWNERS="ID ID"`. It also finds requests inside
   the backup that were not finished.
3. Start the worker and check that every row in `erasures` has `completed_at`.

## Access

| Login | New access |
| --- | --- |
| `finance_private` | Ask for a deletion, add and use confirmations, withdraw consent. It cannot delete an owner's data or undo a withdrawal |
| `finance_worker` | Delete rows, but only of an owner in `erasures`, where it can add none. A policy on each table enforces this, so any other delete finds no rows. A token goes only after its connection has ended |

`finance_sync.owners_with_work` from [0018](0018-bank-events-and-jobs.md) now also returns
the IDs of owners who asked to be deleted. `finance_sync.erase_login` deletes one owner's
sign-in from Supabase's own tables and refuses for anyone who did not ask.

## Not included

- **Screens.** They need a warning that a deletion cannot be undone, and should offer the
  export first.
- **A run against real Supabase and Plaid.** Check there that a new code moves the time in
  `amr`, that deleting a row of `auth.users` also deletes its sessions and authenticators,
  and that Plaid accepts a repeated `/item/remove`.

## Rollout and rollback

Apply 0012 before deploying this code where people sign in or a sync runs. Private
requests return 503 until then. The demo does not use these tables, so the hosted demo can
stay at an older revision. No environment has the private or worker login yet. For one that
does, an administrator runs the statements marked 0022 in `database.provision_worker` and
the ones for these tables in `database.provision_private`.

To roll back, stop the worker, run `make db-rollback` at 0012, then revert the change and
run `make setup`. The downgrade stops without changes while a bank is still disconnecting
or any deletion is recorded, because the older code would sync that bank again and forget
the deletion. It loses the times of withdrawal and the audit record of confirmed actions.
