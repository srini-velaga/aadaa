# Alerts

The private environment emails its owner when bank updates stop or fail, when a request
fails on our side, and when a page fails in somebody's browser. The emails name a problem and never an amount, a bank or a person. The
reasons are in [ADR 0027](adr/0027-failure-alerts.md). The email for a missing backup is
described in [Backups](backups.md#when-the-email-arrives).

**Tested on Google Cloud on 2026-12-25 and 26:** every email below arrived, and so did the
one that says that updates run again. The errors were made up.

| Email | When | How often |
| --- | --- | --- |
| aadaa bank updates have stopped | No run of the bank worker succeeded for 30 minutes | Daily until it is solved, and once when it is |
| aadaa bank update failed | A bank did not answer five times in a row, which takes about 17 hours, or something failed that waiting cannot repair | At most every 12 hours |
| aadaa API error | A request to any other service failed on our side | At most every 12 hours |
| aadaa browser error | A page failed in the browser of someone who is signed in | At most every 12 hours |

A bank that wants a new sign-in sends no email. The Accounts page asks for it.

## Set it up

Do this once bank updates are on. First deploy the worker and the API again, as under "For
a newer version" in [Bank updates](bank-updates.md#3-deploy-then-turn-on). Older versions
write errors in a form that these alerts cannot read, and that can quote a row. Then, in
Cloud Shell:

```sh
cd ~/aadaa
sh infrastructure/deploy-alerts.sh YOUR_PRIVATE_PROJECT YOUR_EMAIL
```

It is safe to repeat. The email for a missing backup uses the same address, so running
this or `deploy-backup.sh` with another one changes all of them.

Browser errors also need the API and the website from the same version or a later one.

Then test all four emails. Wait five minutes first, until Google knows the new alerts.
This writes two made-up errors, and an email about each must arrive within a few minutes:

```sh
for service in aadaa-worker aadaa-api; do
    gcloud logging write aadaa-test "Synthetic error" --severity ERROR \
        --monitored-resource-type cloud_run_revision \
        --monitored-resource-labels "service_name=$service,location=us-east5" \
        --project YOUR_PRIVATE_PROJECT
done
```

For the third one, first let the website publish the files that name a place in our code. In
Vercel, open the private project's **Settings → Deployment Protection** and turn
**Protected Source Maps** off. It is
[on by default](https://vercel.com/docs/deployment-protection/protected-source-maps) in
newer projects. The code is public anyway, and no new deployment is needed.

Then sign in on the private website, open the browser's developer tools and run this under
**Console**. It makes up an error in our code, so it tests the whole way:

```js
const made = new TypeError("Synthetic");
const code = [...document.scripts].find(({ src }) => src.includes("/chunks/"));
made.stack = `    at ${code.src}:1:9999`;
dispatchEvent(new ErrorEvent("error", { error: made }));
```

The [command below](#see-what-happened) must then show a `TypeError` with a file and a line
under it, not a place such as `0hc5zsreujg2c.js:1:9999`. The file can be one of React's,
because the place is made up. Run this test again after an update of Next.js, which decides
how these files are named.

An error sends at most one email in 12 hours. So if one does not come, first look under
[Incidents](https://console.cloud.google.com/monitoring/alerting/incidents) for an earlier
one from the last 12 hours, and test again after that time. A real error in the 12 hours
after the test sends no email either, so do this well before real banks.

For the fourth one, turn bank updates [off](bank-updates.md#to-turn-everything-off) and
wait up to 45 minutes for the email. Turn them on again, and a second email must say that
the problem is over. **If an email never comes, stop here** and fix that before real banks,
because a real failure would look the same.

Read the first email in full too. It must show no amount, bank or name.

## See what happened

Each email is about the first error it saw. This lists all of the last two days, newest
first:

```sh
gcloud logging read 'resource.type="cloud_run_revision" AND
    (severity>=ERROR OR httpRequest.status>=500)' --freshness 2d --limit 50 \
    --format 'table(timestamp, resource.labels.service_name, httpRequest.status,
        httpRequest.requestUrl, jsonPayload.message, textPayload)' --project YOUR_PRIVATE_PROJECT
```

The worker also writes one line for each update. It says how the update ended, how long it
waited to start, how often the bank has failed in a row and when it last worked:

```sh
gcloud logging read 'resource.labels.service_name="aadaa-worker" AND
    "connection"' --freshness 2d --limit 50 \
    --format 'value(timestamp, jsonPayload.message, textPayload)' --project YOUR_PRIVATE_PROJECT
```

This counts what went wrong and what was slow. It lists the errors in browsers by page, the
failed requests, and the slowest request of each endpoint. The last value is the period, at
most `30d`, because Google keeps the lines for 30 days:

```sh
cd ~/aadaa
python3 scripts/list_problems.py YOUR_PRIVATE_PROJECT https://YOUR_WEBSITE 7d
```

- It leaves out what someone searched for, every ID and every person.
- The first request after a quiet time is slow, because Google starts the API for it. So
  look at the typical time too, which is the middle one.
- The times are the API's own. The way through the website comes on top.
- A request that never reached the API is not in the list.

## Bank updates have stopped

Balances and transactions get older, and deletions wait. Nothing is lost.

- **You turned them [off](bank-updates.md#to-turn-everything-off):** this email is the
  reminder. Turn them on when you can, because someone's request to delete their account
  waits too.
- **The database is paused:** see [If Supabase pauses
  the demo](deployment.md#if-supabase-pauses-the-demo). It works the same way here.
- **Cloud Run was stopped by the [spend cap](deployment.md#stop-at-a-fixed-amount):** Google
  emails that too. Find out what used so much, then lift the cap.
- **Otherwise,** look at the errors above and at the last runs of the timer:

  ```sh
  gcloud scheduler jobs describe bank-sweep --location us-east4 \
      --project YOUR_PRIVATE_PROJECT
  ```

The next run continues where the last one stopped. There is nothing to repeat by hand.

## A bank update failed

The line about the update says why:

| It says | Meaning | What to do |
| --- | --- | --- |
| `failed, provider`, after a line with `ProviderUnavailable` | The bank or Plaid does not answer. It is tried again once a day | See [below](#a-bank-does-not-answer) |
| The same after `UnknownAccount` | The person has a new account at that bank | They choose **Try again**, which adds it |
| `ProviderError`, `_InvalidField` or `_NotOffered`, with files and lines | Plaid refused our request, or we could not read its answer | Check the Plaid keys. Otherwise our code has to change |
| `Job … failed:` with files and lines | Our own code failed | Fix it and [deploy the worker](bank-updates.md#3-deploy-then-turn-on). The update is tried again by itself |
| `KeysRejected` | Plaid does not accept our keys, or not for this bank. No token is lost, and it is tried again once a day | See [below](#plaid-does-not-accept-our-keys) |
| `could not use the bank token key` | Google did not open the token. No token is lost, and it is tried again at least once a day | See [below](#the-bank-token-key-cannot-be-used) |
| `exhausted` | It failed for about a week, so nothing tries again | Run it again, as below. If the person had disconnected that bank, ask Plaid's support to end the access, and then [note it](#plaid-has-confirmed-the-end) |
| `No run of job … ever reported back` | The worker was killed or never called three times | Look for a crash, a timeout or a paused queue. If it ends in `now paused`, run it again, as below |
| `The holdings of connection … failed` | Balances arrive, but Plaid has sent no investments for about 17 hours | Look at Plaid's status. Wait |
| `Job … changed no answer` | Our own code could not carry out a [changed answer](adr/0021-linking-a-bank.md) about a possible copy. Totals follow the old answer | Fix it and deploy the worker. The bank's next update tries again. If the bank is not updated by itself, the person gives the answer again. If the bank is paused, run it again, as below |
| `Could not refresh the card list` or `Could not fetch the card list` | The public [list of credit cards](adr/0046-card-list.md) is broken, or was out of reach for two weeks. The last good one stays, and it is tried again once a day | Wait a few days. If it goes on, look at what changed in the list. Our code may have to change |
| Any other `Could not …` with files and lines | One step of the five-minute run failed. The others still ran | It is tried again every five minutes. If it repeats, fix the reason that it names |
| `A run took too long` | It was stopped after almost 10 minutes and is tried again | If it repeats, our code has to change |
| `Exception in ASGI application` with files and lines | A whole run failed, often because the database did not answer | Nothing if the next lines are fine. Otherwise as for a [paused database](#bank-updates-have-stopped) |
| `may still be open after a deletion` | Plaid did not confirm that access ended | Ask Plaid's support to remove that Item |

### A bank does not answer

The [second command above](#see-what-happened) also shows the line with
`ProviderUnavailable`. After that name can come [Plaid's
code](https://plaid.com/docs/errors/). The first places below it are in `plaid.py`. They name
what we asked for, such as `in fetch_balances` or `in sync_transactions`.

- **`INSTITUTION_DOWN` or a similar code:** the bank has an outage. Look at [Plaid's
  status](https://status.plaid.com). Wait.
- **`PRODUCT_NOT_READY`, or no code and `in _page`, `in _last_update` or `in
  fetch_positions` at the end:** Plaid has not read the bank yet. That is normal shortly
  after a bank is connected. If it lasts for more than a day, ask Plaid's support.
- **No code and `in _post` at the end:** Plaid answered with an error page. Look at Plaid's
  status. Wait.
- **`OSError` further down:** Plaid could not be reached. The name after it, such as
  `ConnectTimeout`, says how. Look at Plaid's status. Wait.

### The bank token key cannot be used

The reason is at the end of the line. After a repair, waiting updates run by themselves.

- **`HTTP 403`:** a role is missing. Run
  [`setup-worker.sh`](bank-updates.md#2-accounts-secrets-the-key-and-the-queue) again.
- **`HTTP 400`:** the version of the key is disabled, or waits to be destroyed. In Cloud
  Shell, this shows which:

  ```sh
  key="--key bank-tokens --keyring aadaa --location us-east5 --project YOUR_PRIVATE_PROJECT"
  gcloud kms keys versions list $key
  ```

  For `DESTROY_SCHEDULED`, run `gcloud kms keys versions restore NUMBER $key` within
  30 days. It is disabled then. For `DISABLED`, run
  `gcloud kms keys versions enable NUMBER $key`.
- **`HTTP 404`:** the services name another key. Run
  [`deploy-worker.sh` and `bank-updates.sh on`](bank-updates.md#3-deploy-then-turn-on).
- **`HTTP 429`, `HTTP 5…` or a name such as `ConnectTimeout`:** Google does not answer. Wait.
- **Anything else:** our code has to change.

**If every version says `DESTROYED`,** no stored token opens any more, and the worker would
wait forever for the key. If any version says something else, some tokens still open, so do
not do this.

1. List the banks whose access cannot be ended here. Save the list, and ask Plaid's support
   to remove these Items:

   ```sql
   SELECT source_id FROM provider_connections WHERE state <> 'disconnected';
   ```

2. Let the worker finish without them, in Supabase's SQL editor. The first statement gives
   back the [free bank links](adr/0029-free-bank-links.md) that this ends. It runs only once,
   because it leaves out banks that are disconnected:

   ```sql
   BEGIN;
   UPDATE owners o SET extra_bank_links = extra_bank_links + (
       SELECT count(*) FROM provider_connections c WHERE c.owner_id = o.id
       AND c.state NOT IN ('disconnecting', 'disconnected'));
   UPDATE bank_consents SET withdrawn_at = now()
       WHERE withdrawn_at IS NULL AND connection_id IS NOT NULL;
   UPDATE provider_connections SET state = 'disconnected', next_attempt_at = NULL,
       withdrawn_at = coalesce(withdrawn_at, now()) WHERE state <> 'disconnected';
   DELETE FROM connection_credentials;
   COMMIT;
   ```

3. Once Plaid's support has ended them all, [note it](#plaid-has-confirmed-the-end).
4. Make a new version with `gcloud kms keys versions create --primary $key`. Then every
   person can link their banks again.

### Plaid does not accept our keys

Check that `plaid-client-id` and `plaid-secret` are the ones in Plaid's dashboard, and of
the same environment as `PLAID_ENV`. [Change them](bank-updates.md#going-back) if not.
Waiting updates then run by themselves.

If the keys are right and only one bank is refused, Plaid no longer knows that token. Ask
its support whether the access has ended, naming the bank's `source_id` from
`provider_connections`. If it has and the person had disconnected the bank, let the worker
finish without it, in Supabase's SQL editor. `ID` is the connection in the log line:

```sql
BEGIN;
UPDATE provider_connections SET state = 'disconnected', next_attempt_at = NULL
    WHERE id = 'ID' AND state = 'disconnecting';
DELETE FROM connection_credentials t USING provider_connections c
    WHERE c.owner_id = t.owner_id AND c.id = t.connection_id
      AND c.id = 'ID' AND c.state = 'disconnected';
COMMIT;
```

Then [note the end](#plaid-has-confirmed-the-end).

### Plaid has confirmed the end

A disconnected bank [counts as a cost](adr/0033-costs.md#what-counts) until its end is
confirmed. If Plaid's support has told you that the access ended, store that in Supabase's SQL
editor, with the `source_id` of each bank. If they named the day, write it instead of `now()`,
such as `'2026-12-31Z'`:

```sql
UPDATE provider_connections SET revoked_at = now()
    WHERE source_id IN ('ITEM') AND state = 'disconnected' AND revoked_at IS NULL;
```

### Run a failed update again

Open **Accounts** and choose **Try again** at the bank. Each person does this for their own
banks, because nobody else can reach them.

This is safe at any time and any number of times. An update saves its transactions
together with its place in the bank's list, or neither. So a new run starts from the
last place that was saved, and no transaction is lost or counted twice.

## An API error

Look at the errors above. `503` means that the database, Supabase's sign-in or Plaid did
not answer. That usually passes, unless Google emailed that the
[spend cap](deployment.md#stop-at-a-fixed-amount) was reached. If `Private data
unavailable` repeats, the lines below it name the reason, such as a right that is missing after a migration. After `The bank
service is unavailable`, anything but `ProviderUnavailable` means that Plaid refused the
request, so check the Plaid keys. `The bank token key could not be used` is
explained [here](#the-bank-token-key-cannot-be-used). `500` is a mistake in our code, and the message names
the files and lines. It never holds the text of the error, because that can quote a row.

## A browser error

A page stopped working for someone, or something on it did. Run the
[command above](#see-what-happened). For each kind of error it shows how often it came, the
page, the type of error, and the places in our code, with the innermost first:

```
     2  transactions: TypeError
            apps/web/app/(shell)/transactions/private.ts:41
```

- **A place such as `0hc5zsreujg2c.js:1:23456`** means that the website has been published
  again since, so the place can no longer be looked up. Run the command before you publish.
  If it happens to every place, Protected Source Maps is on, see [Set it up](#set-it-up).
- **`ChunkLoadError`** means that part of the website did not load. That happens to a page
  that was open while a new version was published. Trying again loads the new one.
- **No place at all** means that the browser gave none, or that a browser extension changed
  the page.

The report never holds the text of the error, the address or who it was, because the text
can quote what is on the page. So if the place does not explain it, ask the people you
invited. One browser sends at most five different errors until the page is loaded again, and
the API takes 20 an hour from one person.

Not reported:

- Errors before someone is signed in, and errors on the demo.
- Until the code for signing in and for these reports has loaded: a part of the website that
  does not load, and an error that leaves the page standing.
- Trouble that the page expects and explains, such as "could not be loaded".
