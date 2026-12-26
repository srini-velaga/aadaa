# 0031 · One activity log

Proposed for [RKI-149](https://linear.app/rkive15/issue/RKI-149). The owner asked on
2026-12-25 whether an audit log exists. Until now some actions had a time in their own
table, some had none, and nothing showed the order of what one person did.

## Decision

One table, `activity_events`, holds one row for each action that changes something. The API
and the bank worker write it in the same transaction as the change, so either both are
stored or neither is. There is no event queue or streaming service, because a few people do
not need one, and a report can read the table later.

| Column | What it holds |
| --- | --- |
| `owner_id` | The person's random ID |
| `id` | The event's own random ID |
| `happened_at` | The time, from the database's clock |
| `action` | A name from [`financial_core.activity`](../../packages/financial-core/src/financial_core/activity.py), such as `category_chosen` |
| `record_id` | The random ID of what was changed, such as the transaction. The list of names says which kind of record it is |
| `written_by` | `app`, `worker` or `administrator`, from the database login |

**Nothing private fits in.** No column can hold an amount, and the only text is the name of
the action. The database accepts lowercase letters and underscores there, at most 40, so an
amount, an email or internet address and a file name are refused. It does not know the list
of names, because then every new action would need a migration and a backup before it. The
code can only pass a name from the list.

**Only a change is logged.** Saving the same category again, a request that is refused and
resuming a bank that works leave no event. Neither does repeating a request after a lost
answer. The exceptions are an upload and the start of a link, because each of them adds a
new record, and a new link that we refuse, because Plaid charges for it. One action leaves
one event, also if it changes many rows, such as an import.

**The worker cannot pass for the person.** The database fills in `written_by` from the login,
and neither login may set it. Five actions say what happened to a bank connection, and are
never the person's own, even if `app` wrote them while the person tried that bank:

| Action | What it means |
| --- | --- |
| `bank_needs_sign_in` | The bank asks for a new sign-in |
| `bank_access_ended` | The bank or Plaid said that the access has ended |
| `bank_paused` | Updates failed for days, for whatever reason, and we stopped |
| `bank_link_not_kept` | The person linked the bank, but we ended the access at once, for example because the bank is linked already or Plaid could not give its details |
| `bank_end_unconfirmed` | The person disconnected, but nobody confirmed the end of the access. An administrator may have to [end it](../alerts.md) |

**Signing in is logged once for each session,** at its first request with a full sign-in,
without the internet address. It is stored in a transaction of its own, so it counts even if
that request is refused, and it holds up no other request. The event's ID is calculated from
the session's ID, which is random and cannot be worked out from it. So requests that arrive
together add one event, and the session is not stored.

**It only grows.** The app's login can add and read events, but not change or delete them.
The worker's login can delete them only for a person who asked to be deleted.

## What is not logged

- **Planned bank updates.** `sync_jobs` already records each one with its times
  ([0018](0018-bank-events-and-jobs.md)).
- **Asking for a code, and opening the bank's page.** The action that follows is logged.
- **Reading.** Opening a page changes nothing.
- **Adding or removing an authenticator, and signing out.** Only Supabase stores these.
  Passkeys are logged ([0036](0036-passkeys.md)).
- **Changes by hand in Supabase's SQL editor,** and anything before this version.

`confirmations`, `bank_consents`, `erasures` and `imports` stay as they are.

## How long

Each event is deleted a year after it happened, by the worker's sweep. While the worker is
off, events stay longer. Deleting the account deletes all of them at once, and what must
remain is already in `erasures` ([0022](0022-export-and-deletion.md)). The end of the bank's
access can add one more event, which goes with the last row. Backups hold deleted events for
up to 7 more days.

The [full export](0022-export-and-deletion.md) has them in `activity.csv`. Settings does not
show them yet.

## Reading it

```sh
make activity OWNER=THE_RANDOM_ID ENV_FILE=.env.private
```

It prints one person's events in order, with the time, who wrote it, the action and the
record's ID. It needs the administrator's password, because no login of the apps can read
more than one person.

## Adding an action

1. Add its name to `Activity`.
2. Call `record_activity` in the transaction of the change, and only if something changed.
   `rowcount` is not reliable for an `INSERT`, so use `RETURNING` there.
3. Add the endpoint to `EXPECTED` and to the story in `tests/finance/postgres_activity.py`.

A test compares `EXPECTED` with every endpoint that is not a `GET`, and fails for one that is
missing. It does not see a new kind of change in an endpoint that is listed, or in the
worker.

## Access

Create the logins after 0019, or run this for a private login created before it, and again
after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT (owner_id, id, action, record_id)
    ON public.activity_events TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one
missing login undoes everything that is sent together:

```sql
CREATE FUNCTION finance_sync.expire_activity() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        DELETE FROM public.activity_events
        WHERE happened_at <= now() - interval '1 year'
    $$;
REVOKE ALL ON FUNCTION finance_sync.expire_activity() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION finance_sync.expire_activity() TO finance_worker;
GRANT SELECT, INSERT (owner_id, id, action, record_id), DELETE
    ON public.activity_events TO finance_worker;
CREATE POLICY worker_erases ON public.activity_events AS RESTRICTIVE
    FOR DELETE TO finance_worker
    USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = activity_events.owner_id
    ));
```

The receiver's and the demo's logins need nothing.

## Rollout and rollback

The [privacy policy](https://linear.app/rkive15/issue/RKI-140) must describe these records
first.

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0019 and run the statements above. It adds an empty table and changes no other.
3. Deploy the worker, then the API.

The older code works with the new table. The new code does not work without it: the API
answers 503 to every signed-in request, and the worker's sweep reports an error. The hosted
demo needs nothing.

To go back, deploy the older worker and API. The table can stay, and that worker can still
delete accounts, because an owner's events go with the owner. Nothing deletes events after a
year then. `make db-rollback` at 0019 deletes the whole log.
