# 0032 · Which features people use

Proposed for [RKI-141](https://linear.app/rkive15/issue/RKI-141). Before the beta, we want to
see what the first people use and where they stop.

## Decision

The [activity log](0031-activity-log.md) already has every action that changes something, so
that part is only counted. New is one record for each page that a signed-in person opens.
There is no analytics company, tracking script or cookie. The demo, the homepage and the
sign-in page record nothing.

| Column of `page_openings` | What it holds |
| --- | --- |
| `owner_id` | The person's random ID |
| `id` | The record's own random ID |
| `opened_at` | The time, from the database's clock |
| `page` | One of seven names: `overview`, `trends`, `accounts`, `transactions`, `import`, `investments` or `settings` |

**Nothing else fits in.** The website knows which address belongs to which name and sends only
the name. The API refuses any other name or field, and the database any that is not
lowercase letters and underscores. Not recorded: how long a page was open, a search or
filter, the device, the browser and the internet address.

**Nobody notices when it fails.** The website sends it a second after the page opened, so the
page's own requests go first, and a page that is left sooner doesn't count. It doesn't wait
for the answer and shows no error.
The API takes about 300 records an hour from one person, so that a broken page can't fill
the database. It counts them in memory, so a restart starts over.

**There is no switch to turn it off.** The owner decided this on 2026-12-25. The privacy
policy says that it is recorded for everyone who is signed in.

## How long

The owner decided on 90 days. Each day, the worker deletes the records of the day that is 90
days ago and keeps one row in `page_totals` for each page of that day: how often it was
opened, and by how many people. That names nobody and stays. While the worker is off,
records stay longer. Backups hold deleted ones for up to 7 more days.

Deleting the account deletes the person's records at once. From the request on, they are not
added to any total. Totals from before that stay. The [full export](0022-export-and-deletion.md) has
`page_openings.csv`, because the records are about the person.

## The numbers

```sh
make usage ENV_FILE=.env.private
make usage PERIOD="2026-12-01 2026-12-31" ENV_FILE=.env.private
```

It prints for the last 30 days, or the days given:

- how many people used aadaa, which means that they opened a page, signed in or changed
  something
- how many started linking a bank, and how many of those finished
- each page and each action, with how many people and how often. Those that nobody used are
  there too, with 0

What aadaa or a bank did by itself is not counted. Days are in UTC. For days that are only
left as totals, the openings are counted, but not the people, because the same person would
be counted once for each day. Actions are only known for a [year](0031-activity-log.md#how-long).
The output says so when a period reaches that far back.

**Our own accounts.** `owners.counted` is false for them, so neither the numbers nor the
totals include them. In Supabase's SQL editor, with your own address:

```text
UPDATE public.owners SET counted = false WHERE id = (
    SELECT i.owner_id FROM public.identities i JOIN auth.users u ON u.id = i.subject
    WHERE lower(u.email) = lower('YOUR_EMAIL')
);
```

It must answer `UPDATE 1`.

Totals that exist by then don't change.

## Access

The login `finance_usage` reads across people, which no login of the apps may do. It can read
only who did which action when, who opened which page when, the totals, and whether an
account is counted, and what the [costs](0033-costs.md#access) need. It cannot read the ID of
what was changed, or any other table, and it cannot write any of these.

To create it, add `USAGE_DB_PASSWORD=` to `.env.private` with a password of its own, and run
`make db-usage ENV_FILE=.env.private` once.

Create the other logins after 0020, or run this for a private login created before it, and
again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT (owner_id, page) ON public.page_openings TO finance_private;
```

And for the worker's login, if there is one, apart from the first:

```sql
CREATE FUNCTION finance_sync.expire_pages() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = '' SET timezone = 'UTC'
    AS $$
        -- Only whole days, so that each day is counted once and complete.
        WITH expired AS (
            DELETE FROM public.page_openings
            WHERE opened_at < date_trunc('day', now()) - interval '89 days'
            RETURNING owner_id, page, opened_at::date AS day
        )
        INSERT INTO public.page_totals (day, page, openings, people)
        SELECT day, page, count(*), count(DISTINCT owner_id)
        FROM expired JOIN public.owners o ON o.id = owner_id
        WHERE o.counted
            AND NOT EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = o.id)
        GROUP BY day, page
        ON CONFLICT DO NOTHING
    $$;
REVOKE ALL ON FUNCTION finance_sync.expire_pages() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION finance_sync.expire_pages() TO finance_worker;
GRANT SELECT (owner_id), DELETE ON public.page_openings TO finance_worker;
CREATE POLICY worker_erases ON public.page_openings AS RESTRICTIVE
    FOR DELETE TO finance_worker
    USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = page_openings.owner_id
    ));
```

If `finance_usage` exists before a downgrade, drop it, and create it again after the next
upgrade:

```sql
GRANT finance_usage TO postgres;
DROP OWNED BY finance_usage;
DROP ROLE finance_usage;
```

## Rollout and rollback

The privacy policy must describe these records first.

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0020 and run the statements above.
3. Deploy the worker, then the API, then the website. An older website records nothing.
4. Create `finance_usage`, and mark our own accounts.

The older code works with the new tables. The new code does not work without them: the API
answers 503 to every signed-in request, and the worker's sweep reports an error.

To go back, deploy the older worker and API. The tables can stay, and that worker can still
delete accounts. It deletes a person's page openings in its last step, which can be a week
later while Plaid has not confirmed the end of a bank. Nothing deletes records after 90 days
then. `make db-rollback` at 0020 deletes the records and the totals. Never run it while the
new API is deployed.
