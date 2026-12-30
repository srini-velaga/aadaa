# Bank updates

How to run the bank worker and the receiver for Plaid's updates in the
[private environment](private-environment.md), with real banks. The scripts no longer turn
on Plaid's Sandbox, so pretend banks work on your own computer only. The reasons are in
[ADR 0018](adr/0018-bank-events-and-jobs.md) and [ADR 0021](adr/0021-linking-a-bank.md). The demo has none of this.

**Steps 1 to 5 ran on the real services on 2026-12-25,** with pretend banks. While
updates were off, new links were refused. Not tried yet: going back to an older worker or
receiver, and removing it all for good.

```text
Plaid → aadaa-webhooks (public) → a job in the database
Every 5 minutes: bank-sweep → aadaa-worker (private) → bank-refresh queue → aadaa-worker → Plaid
```

## To turn everything off

In Cloud Shell:

```sh
cd ~/aadaa && sh infrastructure/bank-updates.sh off YOUR_PRIVATE_PROJECT
```

New links and bank updates stop. An update that is running ends within 10 minutes. People
can still sign in and see everything that was saved. If a part fails, the script names it
and does the rest.

**Three things wait while it is off:** deleting an account, ending access at a bank that
someone disconnected, and a changed answer about an account that may be a copy. Totals
follow the old answer until then, and the page may ask for the answer again, which does not
help. All three are remembered and happen once it is on again, with `on` instead of `off`.
Uploaded CSV files that nobody confirmed also stay longer than a day, though they cannot be
used any more. To delete them, run `make db-expire-imports ENV_FILE=.env.private` on your
computer once a day while it is off.

## Cost

Plaid's Trial is free. Other plans charge for each linked bank and month, see
[ADR 0033](adr/0033-costs.md). Google's part is expected to be about USD 0.24 a month, checked on 2026-12-25. The owner accepted about USD 0.20
on 2026-12-24. Google counts these free limits across all projects of a billing account.

| Service | Free | Used |
| --- | --- | --- |
| [Secret Manager](https://cloud.google.com/secret-manager/pricing) | 6 versions, then USD 0.06 each a month. Destroyed ones are free | 4 here, 5 elsewhere with the [backup](backups.md) |
| [Cloud KMS](https://cloud.google.com/kms/pricing) | None. USD 0.06 a month for the key and USD 0.03 for 10,000 uses | 1 key, a few hundred uses |
| [Cloud Scheduler](https://cloud.google.com/scheduler/pricing) | 3 jobs, then USD 0.10 each. A paused job counts | 1 here, 1 for the backup |
| [Cloud Tasks](https://cloud.google.com/tasks/pricing) | 1 million operations | A few hundred |
| [Cloud Run](https://cloud.google.com/run/pricing) | 2 million requests | About 9,000 |
| [Artifact Registry](https://cloud.google.com/artifact-registry/pricing) | 0.5 GB, then USD 0.10 per GB | One more image. It shares most of its layers with the API's |

The worker and the receiver run one instance each at most.

## 1. The two database logins

The [private environment](private-environment.md) must work first. On your computer, run
`git pull && make setup` and add two passwords to `.env.private`, each from
`openssl rand -hex 24`:

```sh
WORKER_DB_PASSWORD=
WEBHOOK_DB_PASSWORD=
```

Create the logins only after every migration is applied, because they get rights to the
tables that exist at that moment. This does both in the right order:

```sh
make db-migrate db-worker ENV_FILE=.env.private
```

`db-worker` refuses to run twice. A later migration can name statements to run by hand for
logins that exist already.

## 2. Accounts, secrets, the key and the queue

In Cloud Shell. It asks for four values, which it does not show: the two passwords above,
and the client ID and the **Production** secret from
[Plaid](https://dashboard.plaid.com/developers/keys).

```sh
cd ~/aadaa && git pull
sh infrastructure/setup-worker.sh YOUR_PRIVATE_PROJECT
```

If it stops because an account or API does not exist yet, wait a minute and run it again.
It continues where it stopped. These values belong only in Secret Manager and your
password manager. The two passwords also stay in `.env.private`.

Plaid's window works with real banks only once it can say what the data is for. In
[Plaid's Dashboard](https://dashboard.plaid.com/link), open **Customize**, then **Link**, and
the default customization. Under **Data Transparency Messaging**, choose at least one use
case, such as tracking and managing one's finances, and publish it. See
[Plaid's guide](https://plaid.com/docs/link/data-transparency-messaging-migration-guide/).

It also creates the key `bank-tokens` in Cloud KMS, which locks the bank tokens. **Never
destroy that key or this Google project** while a bank is linked. There is no copy, so
every bank would have to be linked again, with
[the bank links given back](alerts.md#the-bank-token-key-cannot-be-used).

Then let Google record each use of the key. In the console, open
[Audit Logs](https://console.cloud.google.com/iam-admin/audit) for this project, tick
**Cloud Key Management Service (KMS) API**, then **Data Read**, and save.

| May read or use | API | Worker | Receiver |
| --- | --- | --- | --- |
| `plaid-client-id`, `plaid-secret` | Yes | Yes | Yes |
| The key `bank-tokens` | Yes | Yes | |
| `worker-db-password` | | Yes | |
| `webhook-db-password` | | | Yes |

## 3. Deploy, then turn on

```sh
sh infrastructure/deploy-worker.sh YOUR_PRIVATE_PROJECT POOLER_HOST PROJECT_REF
sh infrastructure/bank-updates.sh on YOUR_PRIVATE_PROJECT
```

The first script checks that the receiver reaches the database and refuses a forged
update, and that nobody can call the worker from the internet, you included. If the
forged update gets a 503, the receiver could not ask Plaid, so check the Plaid keys.

The second one runs the schedule once and waits up to five minutes for the worker's
answer to appear in Google's log. Only then does it let the API offer links. If any step
fails, it turns everything off again.
Right after the first deployment, Google can need a few minutes to apply new roles, so
try it once more then.

**For a newer version,** apply new migrations first. Then run `cd ~/aadaa && git pull`,
`deploy-worker.sh` and `deploy-api.sh` in Cloud Shell. Neither turns anything on or off.
If the environment still runs with pretend banks, follow
[Moving to real ones](#moving-from-pretend-banks-to-real-ones) instead.
If a version renames a setting of the API, remove the old one by hand:

```sh
gcloud run services update aadaa-api --region us-east5 --project YOUR_PRIVATE_PROJECT \
    --remove-env-vars OLD_NAME
```

### Moving from the older key

Until 2026-12-25 the key was in Secret Manager as `bank-token-keys`. Tokens that it locked
do not open with the new one. While bank updates are on:

1. On the site, disconnect every bank. Everyone who uses this environment has to do so for
   their own. After a few minutes, this must say 0 in Supabase's SQL editor:

   ```sql
   SELECT count(*) FROM connection_credentials t
   JOIN provider_connections c ON c.owner_id = t.owner_id AND c.id = t.connection_id
   WHERE c.state <> 'disconnected';
   ```

2. In Cloud Shell, run `bank-updates.sh off`. Then count again, because somebody may have
   linked a bank meanwhile. If it is not 0, turn updates on and go back to step 1.
3. Make a [backup](backups.md) and wait until it has succeeded. On your computer, run
   `git pull && make setup`, then `make db-migrate ENV_FILE=.env.private`. In Supabase's SQL
   editor, run the statements of [ADR 0028](adr/0028-provider-details.md) for logins that
   exist already, the one of [ADR 0004](adr/0004-verified-sessions.md) that lets sessions end
   after 7 days, and the `GRANT` of [ADR 0029](adr/0029-free-bank-links.md#access). The banks
   that were disconnected still use up free links, so
   [give those back](adr/0029-free-bank-links.md#changing-the-number).
4. In Cloud Shell, run `git pull`, then `setup-worker.sh`, `deploy-worker.sh`,
   `deploy-api.sh` and `bank-updates.sh on`.
5. Run the first check of step 4 below. It says that `bank-token-keys` is still there and
   must find nothing else. Then delete it there, and from your password manager:

   ```sh
   gcloud secrets delete bank-token-keys --project YOUR_PRIVATE_PROJECT
   ```

6. Make a [backup](backups.md) by hand again. Older copies hold tokens of the older key. If
   one of them is restored, the worker reports for about a week that it cannot open those
   tokens. That is harmless, because their access has ended.

**Versions from before this change do not start any more** once `bank-token-keys` is
deleted, so neither the API nor the worker can simply be sent back to one. If it has to be,
disconnect every bank, make a new secret of that name first with
`echo "k1:$(openssl rand -base64 32)"`, and give both accounts the role to read it.

### Moving from pretend banks to real ones

An environment that has run with the Sandbox changes over like this, while bank updates are
on and **before the new version is online**, because only the Sandbox can end the access of
a pretend bank:

1. On the site, disconnect every pretend bank and archive its accounts, or their last
   balances go on counting. Everyone who uses this environment has to do so for their own.
   After a few minutes, the count in step 1
   [above](#moving-from-the-older-key) must say 0.
2. In Cloud Shell, run `bank-updates.sh off`. Then count again, because somebody may have
   linked a bank meanwhile. If it is not 0, turn updates on and go back to step 1.
3. Make a [backup](backups.md) and wait until it has succeeded.
4. Store the **Production** secret from [Plaid](https://dashboard.plaid.com/developers/keys) as a
   new version of `plaid-secret`, as described at the [end of this page](#going-back). The
   client ID stays the same. Choose the use case in Plaid's Dashboard, as in
   [step 2](#2-accounts-secrets-the-key-and-the-queue).
5. In Supabase's SQL editor, delete the [costs of test users](adr/0033-costs.md) and set the
   [number of banks](adr/0029-free-bank-links.md#changing-the-number) that can be linked.
   Both must happen before the first real bank.
6. Apply new migrations, if there are any. In Cloud Shell, run `git pull`,
   `deploy-worker.sh`, `deploy-api.sh` and `bank-updates.sh on`. The first script has Plaid
   look up a key, so a forged update that gets a 503 instead of a refusal means a wrong
   secret.
7. Destroy the older version of `plaid-secret`.
8. Link one real bank. Its accounts must appear with an update within about ten minutes, and
   nothing may arrive from the [alerts](alerts.md). Compare it with the bank's own app for a
   week before you link the next one.

If a pretend bank is left over after all, for example from an older backup, the worker counts
its access as ended and does not ask Plaid. Archive its accounts then. **Going back** to a
version from before this change needs the Sandbox secret again, and real banks must be
disconnected first.

## 4. Check it

**Who can reach what.** In Cloud Shell:

```sh
python3 -m scripts.check_worker_access DEMO_PROJECT YOUR_PRIVATE_PROJECT
```

It reports every role on the whole project except yours and those of Google's own agents.
One may be an account ending in `-compute@developer.gserviceaccount.com` with
`roles/editor`. Google may add that one by itself, and nothing here uses it. Remove the
role:

```sh
gcloud projects remove-iam-policy-binding YOUR_PRIVATE_PROJECT --role roles/editor \
    --member serviceAccount:NUMBER-compute@developer.gserviceaccount.com
```

The next two checks need pretend banks, so they only work with a version from before
[the move to real ones](#moving-from-pretend-banks-to-real-ones).

**With pretend banks.** Bank updates must be on, or linking answers 503. On your computer,
with `.env.plaid` from the [development guide](development.md#plaids-sandbox) and the three
lines for [test users](private-environment.md#5-check-it) in `.env.private`:

```sh
make check-bank-updates ENV_FILE=.env.private
```

It also needs `BANK_TOKEN_KMS_KEY` in `.env.private`, which is
`projects/YOUR_PRIVATE_PROJECT/locations/us-east5/keyRings/aadaa/cryptoKeys/bank-tokens`.
It asks for a Google sign-in, which you print in Cloud Shell with
`gcloud auth print-access-token`. That lets it open the test user's tokens, ends after an
hour and is kept in memory only. Then it links two pretend banks
to a test user, sends a real Plaid update, breaks a sign-in and opens a page where you
repair it as `user_good` with `pass_good`. Last, the worker deletes the test user. Most
of the time it waits for the schedule, so allow 40 minutes. The session that it uses ends
after an hour. Write the time that it measures into ADR 0018.

If the computer goes off in the middle, run it again. It first has the test users that are
left deleted, and the worker ends their access at the pretend banks.
Afterwards, delete the Supabase secret key again, and `.env.plaid`, so that Plaid's keys
are only in Secret Manager and your password manager.

**On real devices.** Bank updates must be on. On your computer, with the three lines for
test users in `.env.private`:

```sh
make try-devices ENV_FILE=.env.private
```

It makes a test user and shows their address and, each time you press Enter, the two codes
for signing in. The site's emails go to
[Resend's test address](https://resend.com/docs/dashboard/emails/send-test-emails), so none
arrives. On a computer, an iPhone and an Android phone, and in the app on a phone's home
screen:

1. **Leave your own account first.** Sign out, or use a private window. Then wait a minute
   and sign in on the private site as the test user. When the site asks for the code from
   the email, press Enter on the computer. Wait a minute again before the next device.
2. Open **Accounts**. If it shows anything but pretend banks, you are in your own account,
   so stop. Otherwise connect a bank and search for `Platypus OAuth Bank`. It
   [opens a page of its own](https://plaid.com/docs/link/oauth/) and takes any name and
   password. Check that you come back to the site and that the bank appears with accounts.
   On the next device, choose another bank whose page opens the same way, such as Chase,
   because the site warns about a bank that is there already. In the Sandbox, Plaid shows a
   page of its own instead of the bank's. **Never type a real password.** At one of the banks,
   share only accounts without any transaction, such as unused savings or a mortgage, and check
   that the site shows none. Such a bank must update too.

Then type `done`, and keep the computer awake. It checks that the key at Google sealed each access, waits until the
worker has updated every bank, and has the test user deleted. Allow 30 minutes, and
afterwards delete the Supabase secret key again.

**The off switch.** Run `off`, open **Accounts** on the site and check that saved accounts
still show. In Cloud Shell, this must print nothing, which means that the API can no longer
make links or open bank tokens:

```sh
gcloud run services describe aadaa-api --project YOUR_PRIVATE_PROJECT \
    --region us-east5 --format json | grep -E 'PLAID|BANK'
```

Then run `on`.

## 5. Emails about failures

Set up the [alerts](alerts.md), so that a failed update does not go unnoticed.

## Going back

- **Worker or receiver:** as in the deployment guide's [Rollback](deployment.md#rollback),
  with `aadaa-worker` or `aadaa-webhooks` as the service, and with
  `--project YOUR_PRIVATE_PROJECT`. The next `deploy-worker.sh` moves both to the newest
  version again.
- **Before 2026-12-25:** versions from then need [the older
  key](#moving-from-the-older-key).
- **Before the move to real banks:** such versions use Plaid's Sandbox, so with the
  production secret nothing works. See [the move](#moving-from-pretend-banks-to-real-ones).
- **API:** the switch refuses to report success while the API is held at an older version,
  because that version keeps the settings it was made with. It prints the command to run.
- **Restoring a backup:** follow [Backups](backups.md#restore-for-real). In its step 1, turn
  bank updates off with the script. In a new Supabase project, run `deploy-worker.sh` with
  the new values in step 7. Turn them on only in step 8, or deleted people and
  disconnected banks come back.
- **Remove it for good:** while it is still on, disconnect every bank and wait until none
  is `disconnecting`. Only the worker can end the access, and only with the key `bank-tokens`.
  Then run `off`, and delete the two services, the queue, the schedule and the four
  secrets. Destroy the key last.

To change a password or a Plaid key, change it at its source, which is `ALTER ROLE` in
Supabase's SQL editor for a database login. Then store it, and paste it when the first
line waits. It will not appear on screen:

```sh
read -rs VALUE
printf %s "$VALUE" | gcloud secrets versions add NAME --data-file - \
    --project YOUR_PRIVATE_PROJECT
unset VALUE
```

Run `deploy-worker.sh` and `bank-updates.sh on`, and destroy the old version. Change a
database password in `.env.private` too, because restoring a backup reads it from there.
The key `bank-tokens` is different, as
[ADR 0021](adr/0021-linking-a-bank.md#protecting-the-tokens) explains.
