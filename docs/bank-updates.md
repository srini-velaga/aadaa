# Bank updates

How to run the bank worker and the receiver for Plaid's updates in the
[private environment](private-environment.md), with Plaid's Sandbox and its pretend
banks. The reasons are in [ADR 0018](adr/0018-bank-events-and-jobs.md) and
[ADR 0021](adr/0021-linking-a-bank.md). The demo has none of this.

**Steps 1 to 5 ran on the real services on 2026-12-25,** with pretend banks. While
updates were off, new links were refused. Not tried yet: going back to an older worker or
receiver, and removing it all for good. Real banks are refused by the code until a separate
decision.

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

Expected: about USD 0.24 a month, checked on 2026-12-24. The owner accepted about USD 0.20
on the same day. Google counts these free limits across all projects of a billing account.

| Service | Free | Used |
| --- | --- | --- |
| [Secret Manager](https://cloud.google.com/secret-manager/pricing) | 6 versions, then USD 0.06 each a month. Destroyed ones are free | 5 here, 5 elsewhere with the [backup](backups.md) |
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

Then make the key that locks the bank tokens, and **save the whole line in your password
manager** as `bank-token-keys`. If it is lost, every bank has to be linked again.

```sh
echo "k1:$(openssl rand -base64 32)"
```

## 2. Accounts, secrets and the queue

In Cloud Shell. It asks for five values, which it does not show: the two passwords above,
the client ID and the **Sandbox** secret from
[Plaid](https://dashboard.plaid.com/developers/keys), and the line with the key.

```sh
cd ~/aadaa && git pull
sh infrastructure/setup-worker.sh YOUR_PRIVATE_PROJECT
```

If it stops because an account or API does not exist yet, wait a minute and run it again.
It continues where it stopped. These values belong only in Secret Manager and your
password manager. The two passwords also stay in `.env.private`. The Sandbox keys are in
`.env.plaid` only until step 4 is done.

| May read | API | Worker | Receiver |
| --- | --- | --- | --- |
| `plaid-client-id`, `plaid-secret` | Yes | Yes | Yes |
| `bank-token-keys` | Yes | Yes | |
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

The second one runs the schedule once and waits for the worker's answer. Only then does
it let the API offer links. If any step fails, it turns everything off again.
Right after the first deployment, Google can need a few minutes to apply new roles, so
try it once more then.

**For a newer version,** apply new migrations first. Then run `cd ~/aadaa && git pull`,
`deploy-worker.sh` and `deploy-api.sh` in Cloud Shell. Neither turns anything on or off.
If a version renames a setting of the API, remove the old one by hand:

```sh
gcloud run services update aadaa-api --region us-east5 --project YOUR_PRIVATE_PROJECT \
    --remove-env-vars OLD_NAME
```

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

**With pretend banks.** Bank updates must be on, or linking answers 503. On your computer,
with `.env.plaid` from the [development guide](development.md#plaids-sandbox) and the three
lines for [test users](private-environment.md#5-check-it) in `.env.private`:

```sh
make check-bank-updates ENV_FILE=.env.private
```

It asks for `bank-token-keys` and keeps it in memory only. Then it links two pretend banks
to a test user, sends a real Plaid update, breaks a sign-in and opens a page where you
repair it as `user_good` with `pass_good`. Last, the worker deletes the test user. Most
of the time it waits for the schedule, so allow 40 minutes. The session that it uses ends
after an hour. Write the time that it measures into ADR 0018.

If the computer goes off in the middle, run it again. It first has the test users that are
left deleted, and the worker ends their access at the pretend banks.
Afterwards, delete the Supabase secret key again, and `.env.plaid`, so that Plaid's keys
are only in Secret Manager and your password manager.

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
- **API:** the switch refuses to report success while the API is held at an older version,
  because that version keeps the settings it was made with. It prints the command to run.
- **Restoring a backup:** follow [Backups](backups.md#restore-for-real). In its step 1, turn
  bank updates off with the script. In a new Supabase project, run `deploy-worker.sh` with
  the new values in step 7. Turn them on only in step 8, or deleted people and
  disconnected banks come back.
- **Remove it for good:** while it is still on, disconnect every bank and wait until none
  is `disconnecting`. Only the worker can end the access, and only with `bank-token-keys`.
  Then run `off`, and delete the two services, the queue, the schedule and the five
  secrets.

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
`bank-token-keys` is different: an old key must stay in the list, as
[ADR 0021](adr/0021-linking-a-bank.md#protecting-the-tokens) explains.
