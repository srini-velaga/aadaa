# Private environment

How to set up the copy of aadaa that holds real accounts. It has its own Supabase,
Google Cloud and Vercel projects and shares nothing with the public demo. The reasons are
in [ADR 0023](adr/0023-private-environment.md), and the parts both use are explained in
the [deployment guide](deployment.md).

**Steps 1 to 5 ran on the real services on 2026-12-24,** and the checks with test users
and for anything shared passed. The owner did the sign-in checks by hand and tried
[going back](#going-back) on 2026-12-25.

**What may go in:** the first check in
[RKI-92](https://linear.app/rkive15/issue/RKI-92) passed on 2026-12-25, so the owner may
type in real balances. Real CSV files wait until the version with the upload is online here
and checked, and real banks may be connected since the second check passed.

Nothing here updates by itself. A merge to main changes only the demo. Once it all works,
add the bank worker with [Bank updates](bank-updates.md) and the emails about failures
with [Alerts](alerts.md).

## Cost

Expected: USD 0 a month, checked on 2026-12-24.

- **Supabase Free** allows two active projects. The demo and this one use both.
- **Google** counts its free limits across both projects. This one adds three
  secret versions to the demo's two, out of
  [six free](https://cloud.google.com/secret-manager/pricing). An old version counts until
  it is destroyed.
  Old API images are deleted, because more than 0.5 GB costs about USD 0.10 per GB.
- **Gmail** sends [500 emails a day](https://support.google.com/mail/answer/22839) for free,
  to anyone. See [Sign-in emails](#sign-in-emails).

## Secrets

Never put one in chat, a commit, an issue or a Vercel setting. Never reuse one from the
demo.

| Secret | Where it goes |
| --- | --- |
| Supabase database password | Your password manager and `.env.private` on your computer |
| Private login password | `.env.private`, and Secret Manager as `private-db-password` |
| Backup login password | Secret Manager as `backup-db-password`, and `.env.private` only during the setup |
| Private key of the backups | Your password manager and a second place. Never Google Cloud |
| Gmail app password | Supabase's email settings only. It opens the whole mailbox |
| Supabase secret key, for the check in step 5 | `.env.private`. Delete the key after the check |

The project ref, the publishable key and the signing key's public half are not secret.

## 1. Accounts and sign-in settings

**Gmail.** Use the account that belongs to aadaa, not your own. Turn on
[2-Step Verification](https://myaccount.google.com/signinoptions/twosv), then create an
[app password](https://myaccount.google.com/apppasswords) named `aadaa Supabase`. Google
shows it once.

**Supabase.** Create a project named `aadaa-private` and follow
[step 1 of the deployment guide](deployment.md#1-supabase), with these names. Then, under
**Authentication**:

1. **Sign In / Providers:** turn off **Allow new users to sign up**. Email is the only
   provider that stays on, with **Confirm email** and **Secure email change**. Phone stays
   off. In the settings of Email, set **Email OTP expiration** to 600 seconds and **Email
   OTP length** to 8. `make check-private` checks only the length.
2. **Emails → SMTP Settings:** turn on custom SMTP. Sender and user are both the Gmail
   address, name `aadaa`, host `smtp.gmail.com`, port `465`. The password is the app
   password, without spaces. Then set the emails under **Rate Limits** to `15` an hour.
3. **Emails → Templates:** in both **Magic link or OTP** and **Confirm sign up**, set
   the subject to `Your aadaa sign-in code` and replace the body with
   `<p>Your aadaa code is {{ .Token }}</p>`. The default subjects do not mention a code.
4. **Emails:** turn on the notices for an MFA method that was added or removed.
5. **Multi-Factor:** turn on enrolling and verifying **TOTP**. Keep every other method
   off, and passkeys until you follow [Passkeys](#passkeys).
6. **Audit Logs:** turn off **Write audit logs to the database**. That copy would keep the
   email address of a deleted person ([ADR 0022](adr/0022-export-and-deletion.md)).

Under **Project Settings → JWT Keys**, the current key must be **ECC (P-256)**. If it is a
shared secret, select **Migrate JWT secret**, then **Rotate keys**.

**Google Cloud.** In the [console](https://console.cloud.google.com), create a second
project, connect it to your billing account and set its own
[spend cap](deployment.md#stop-at-a-fixed-amount). It also stops the
bank worker and the [backup](backups.md#when-the-email-arrives). Old copies are still
deleted after five days, so do not wait for the next month.

## 2. Tables and the private login

On your computer, in a clone where `make setup` has worked, create `.env.private`.
Generate the login password with `openssl rand -hex 24`.

```sh
POSTGRES_HOST=aws-0-us-east-2.pooler.supabase.com
POSTGRES_PORT=5432
POSTGRES_DB=postgres
POSTGRES_USER=postgres.PROJECT_REF
POSTGRES_PASSWORD=
PRIVATE_DB_PASSWORD=
PGSSLMODE=verify-full
PGSSLROOTCERT=/full/path/to/prod-ca-2021.crt
```

```sh
chmod 600 .env.private
make db-migrate db-private ENV_FILE=.env.private
```

If Supabase refuses the password, reset it under **Database → Settings** and put the new
one into the file. After a few wrong tries it may block your address for a while.

Never run `db-seed` or `db-demo` with this file. `db-private` creates the login that the
API uses and removes the access of Supabase's own API roles. It refuses to run twice.

Count the passwords that `.env.demo` and `.env.private` share. The answer must be 0. No
answer means that the path is wrong:

```sh
DEMO=PATH_TO/.env.demo
test -r "$DEMO" && cat "$DEMO" .env.private | grep PASSWORD= | cut -d= -f2- |
    sort | uniq -d | wc -l
```

## 3. The API

Open Cloud Shell. If the certificate is not there from the demo, upload it with the
**Upload** menu. Choose the project first. The second line must print the ID of your private
project, never `aadaa-demo`. If it prints an error or another ID, stop.

```sh
export CLOUDSDK_CORE_PROJECT=YOUR_PRIVATE_PROJECT REGION=us-east5
gcloud projects describe "$CLOUDSDK_CORE_PROJECT" --format 'value(projectId)'
```

Then run this once. Paste the private login password when it waits. It will not appear on
screen.

```sh
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
    secretmanager.googleapis.com
gcloud artifacts repositories create aadaa --repository-format docker \
    --location "$REGION"
gcloud iam service-accounts create aadaa-api
gcloud secrets create supabase-ca --data-file "$HOME/prod-ca-2021.crt"
read -rs PASSWORD
printf %s "$PASSWORD" | gcloud secrets create private-db-password --data-file -
unset PASSWORD
for secret in supabase-ca private-db-password; do
    gcloud secrets add-iam-policy-binding "$secret" --role roles/secretmanager.secretAccessor \
        --member "serviceAccount:aadaa-api@$CLOUDSDK_CORE_PROJECT.iam.gserviceaccount.com"
done
cd ~/aadaa && git pull
gcloud artifacts repositories set-cleanup-policies aadaa --location "$REGION" \
    --policy infrastructure/image-cleanup.json --no-dry-run
```

If a line fails because an account or API does not exist yet, wait a minute and repeat it.
For the password, repeat all three lines from `read` to `unset`. In a new Cloud Shell
session, run the `export` line first, or the command could reach the demo's project. When
everything has worked, run `unset CLOUDSDK_CORE_PROJECT`.

Deploy now, and again whenever you want a newer API. If the newer version has a new
migration, first run `git pull` and `make db-migrate ENV_FILE=.env.private` on your
computer. Then do in Supabase's SQL editor what the migration's ADR lists for
`finance_private`. Repeating a `GRANT` does no harm. Without this the private pages stop
working, and the script cannot see that.

The publishable key is what makes this the private environment, so never leave it out.

```sh
cd ~/aadaa && git pull
sh infrastructure/deploy-api.sh PROJECT_ID POOLER_HOST PROJECT_REF PUBLISHABLE_KEY
```

The script pins the public half of Supabase's signing key, refuses to deploy into the
demo's project, and checks that the API refuses a made-up session and has no demo data.
It ends with the address for step 4.

If you rotate the signing key later, deploy again, because the API refuses sessions signed
by any other key. While Supabase lists more than one key, set `SUPABASE_KEY_ID` to the ID
of the current one.

## 4. The website

Still in Cloud Shell. The Vercel project has no Git connection, so a push
cannot change it. `infrastructure/vercel.sh` installs Vercel's tool in the one version that
its lock file names, because it runs next to your Google and Vercel logins.

```sh
vc() { sh ~/aadaa/infrastructure/vercel.sh "$@"; }
vc login
vc project create aadaa-private
vc project update aadaa-private --framework nextjs --root-directory apps/web \
    --node-version 24.x
vc api /v9/projects/aadaa-private -X PATCH -F autoExposeSystemEnvs=true --silent
add() { vc env add "$1" --value "$2" --environment production --no-sensitive --yes \
    --project aadaa-private; }
add ENABLE_EXPERIMENTAL_COREPACK 1
add API_BASE_URL ADDRESS_FROM_STEP_3
add SUPABASE_ISSUER https://PROJECT_REF.supabase.co/auth/v1
add SUPABASE_PUBLISHABLE_KEY PUBLISHABLE_KEY
add DEMO_URL https://YOUR_DEMO_SITE
```

`DEMO_URL` has no slash at the end. The homepage uses it only for its links to the demo.
Without it the homepage has no demo section, and everything else works.

The `api` line lets the build see that it runs on Vercel, which hides the `/preview` pages.
To change a value later, define `vc` and `add` again, this time with `--force` after
`--yes`. Then run `add` for that value and publish.

This prints the website's address. If it stops with an error, publish once with
`https://aadaa-private.vercel.app` and read the address in the output:

```sh
vc api /v9/projects/aadaa-private/domains --raw |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["domains"][0]["name"])'
```

Publish now, and again whenever you want a newer website:

```sh
cd ~/aadaa && git pull
sh infrastructure/deploy-web.sh aadaa-private https://WEBSITE_ADDRESS
```

It uploads one commit, and then checks that sign-in is on and that a made-up session is
refused. If a change touches the API too, deploy the API first.

### Passkeys

Optional, and only once migration 0022, its SQL and the API and website that belong to it are
online ([ADR 0036](adr/0036-passkeys.md#rollout)). In Supabase, under **Authentication →
Passkeys**, turn them on and save these values:

| Field | Value |
| --- | --- |
| Relying Party Display Name | `aadaa` |
| Relying Party ID | The website's address without `https://`, such as `aadaa-private.vercel.app` |
| Relying Party Origins | The whole address without a slash at the end, such as `https://aadaa-private.vercel.app` |

Then define `vc` and `add` as in step 4, run `add PASSKEYS on` and publish the website again.
Changing the Relying Party ID later makes every passkey useless, so people have to add theirs
again. Until then they sign in with the codes.

### Robot check

Optional, and only once the website and its privacy page name Cloudflare
([ADR 0060](adr/0060-robot-check.md)). Keep to this order. The other way round, nobody can sign
in until the website is published.

1. In the [Cloudflare dashboard](https://dash.cloudflare.com), open **Turnstile** and add a
   widget. The free plan is enough. Cloudflare needs no domain of ours.

   | Field | Value |
   | --- | --- |
   | Widget name | `aadaa` |
   | Hostname | The website's address without `https://`, such as `aadaa-private.vercel.app` |
   | Widget mode | **Managed** |
   | Pre-clearance | No |

   It shows a site key and a secret key. The secret key goes to Supabase only.
2. Define `vc` and `add` as in step 4, run `add TURNSTILE_SITE_KEY SITE_KEY` and publish the
   website again. The site now sends proof that Supabase doesn't ask for yet. Sign in once with
   a passkey and once with the codes.
3. In Supabase, under **Authentication → Attack Protection**, turn on **Enable CAPTCHA
   protection**, choose **Turnstile by Cloudflare**, paste the secret key and save.
4. Reload every tab that is open, because older ones don't have the check. Then sign out and
   sign in again, both ways, on the computer and on a phone. If it fails, turn the
   setting in Supabase off again. That alone brings sign-in back.

`make check-private` says whether the check is on. To turn it off, start with Supabase, then run
`vc env rm TURNSTILE_SITE_KEY production --yes --project aadaa-private` and publish.

## 5. Check it

**With test users.** In Supabase, create a secret key under **Project Settings → API
Keys**. Add three lines to `.env.private`:

```sh
API_BASE_URL=
SUPABASE_PUBLISHABLE_KEY=
SUPABASE_SECRET_KEY=
```

Run `make check-private ENV_FILE=.env.private`. It makes two test users and proves on
the real services that sign-ups are off, an email code has at least 8 digits and
alone opens nothing, a session ends after 7 days, neither user can see or change the other's
account, a reset or sign-out ends a session at once, and an export needs a new
authenticator code. Where passkeys are on, it also proves that one opens nothing until a new
code has allowed it. Then it deletes them. It never reads or changes other accounts. If
it is interrupted, fails or names a test user that is left, delete the
`delivered+aadaa-…` users in Supabase.
Afterwards, delete the secret key in Supabase and its line in the file.

**That nothing is shared.** In Cloud Shell:

```sh
cd ~/aadaa
python3 -m scripts.check_separate DEMO_PROJECT https://aadaa-seven.vercel.app \
    PRIVATE_PROJECT https://WEBSITE_ADDRESS
```

**By hand**, as yourself:

1. Follow [Invite someone](deployment.md#invite-someone) for your own address.
2. Go through the checks in [ADR 0020](adr/0020-authenticator-setup.md#check-on-a-real-project)
   and steps 5 and 6 in [ADR 0015](adr/0015-browser-sign-in.md#hosted-setup). The
   script already covers the third check and the session part of the fifth.
3. Open `/preview/charts` on the website. It must answer 404.
4. Signed out, open `/` and `/accounts`. The first shows the homepage and the second
   asks you to sign in. Neither shows the app's menu.
5. Try going back once, as below.

## 6. Nightly backup

Supabase's free plan makes no backups. Follow [Backups](backups.md) before any real data
goes in.

## Sign-in emails

Supabase sends its codes and security notices through the aadaa Gmail account. That is free
and reaches any address, which Resend only does with a domain of your own. It is meant for
the first few invited people. With a domain, use a mail service again, because its key can
only send, while an app password opens the whole mailbox.

**To switch**, email everyone who has an account, because the
[privacy policy](../apps/web/app/privacy/policy.tsx) promises that. Publish a website whose
policy names Gmail. Then change the SMTP settings and the rate limit as in
[step 1](#1-accounts-and-sign-in-settings), and test:

1. Sign out, or open a private window, and ask for a code for your own address. Entering
   it must work. The email comes from the Gmail address.
2. Under **Authentication → Users**, create a user with **Auto Confirm User** for a second
   address of yours at another mail provider. Ask for a code for it on `/sign-in`. When it
   arrives, delete that user. Without [access](deployment.md#invite-someone) it opens no
   data. If the email is in the spam folder, tell the people you invite to look there.

**Limits.** Gmail blocks an account that sends more than
[500 emails in a day](https://support.google.com/mail/answer/22839) for up to 24 hours.
Supabase stops at 15 an hour for everyone together, which stays below that. Then nobody
gets a new code or security notice until the hour is over, and the sign-in page doesn't
say so. Passkeys and open sign-ins keep working.

**If a code doesn't come,** look in the spam folder, then in the **Sent** folder of the
Gmail account, then in Supabase under **Logs → Auth**:

| What it says | What to do |
| --- | --- |
| `email rate limit exceeded` | Wait an hour. `make check-private` uses a few emails too |
| `535` or `Username and Password not accepted` | Create a new app password. Changing the password of the Google account ends the old one |
| `Daily user sending limit exceeded` | Wait up to a day |

**Keep the mailbox clean and to yourself.** Every email stays in **Sent**, with the address
of the person and the code, which works for 10 minutes. Once someone has an authenticator,
a code alone opens nothing. But during an [invitation](deployment.md#invite-someone) or a
[reset](deployment.md#reset-a-lost-authenticator), whoever can read this mailbox could be
first. So nobody else may have its password or the app password. Delete old emails now and
then, and empty the trash, which Gmail otherwise keeps for up to 30 days. When someone tells
you that they deleted their account, do it for their emails at once.

**To go back to Resend**, in this order:

1. Email everyone who has an account. Then publish a policy that names Resend too, and keeps
   both lines about Gmail for now.
2. In Supabase, set sender `onboarding@resend.dev`, host `smtp.resend.com`, port `465`,
   user `resend` and a key that can only send as the password. Without a domain it
   [reaches only your own address](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain),
   so invited people need their passkey.
3. Delete the sent emails in Gmail, empty the trash and remove the
   [app password](https://myaccount.google.com/apppasswords). Only then take Gmail out of
   the policy, the [delete screen](<../apps/web/app/(shell)/settings/your-data.tsx>) and
   [ADR 0022](adr/0022-export-and-deletion.md#what-is-left).

## Updating it

1. Take a backup before every deployment, migration or change by hand:
   `gcloud run jobs execute aadaa-backup --region us-east5 --wait --project YOUR_PRIVATE_PROJECT`.
2. If the [privacy policy](../apps/web/app/privacy/policy.tsx) changes, email everyone
   who has an account first.
3. Apply new migrations, then what each one's ADR lists for the private and the worker's
   logins.
4. Deploy the [bank worker](bank-updates.md), the [API](#3-the-api) and then the
   [website](#4-the-website), unless a change's ADR gives another order.

Check with test users of your own. Never open, ask for or take screenshots of another
person's data. Don't test with real banks: Plaid's Trial allows ten connections in all,
and removing one frees none.

## Going back

On 2026-12-25 the API and the website each went back one version and forward again on the
real services. After each move the sign-in page opened, and the API refused a made-up
session.

- **API:** as in the deployment guide's [Rollback](deployment.md#rollback), with
  `--project YOUR_PRIVATE_PROJECT` added to each command.
- **Website:** use **Instant Rollback** on the Vercel project, or run
  `sh ~/aadaa/infrastructure/vercel.sh rollback OLD_VERSION`, with its ID or address. The free
  plan goes back one version. After that, a newly published version
  [does not go live by itself](https://vercel.com/docs/instant-rollback#undo-a-rollback).
  Run `sh ~/aadaa/infrastructure/vercel.sh promote ADDRESS_OF_THE_NEW_VERSION` once.
- **Database:** never roll it back, because that can delete data. Fix it with a new
  migration. After restoring a backup, follow
  [ADR 0022](adr/0022-export-and-deletion.md), or deleted people come back.
- **Take everything offline:** `sh ~/aadaa/infrastructure/vercel.sh project pause aadaa-private` stops
  the website, and
  `gcloud run services delete aadaa-api --region us-east5 --project YOUR_PRIVATE_PROJECT`
  stops the API. The data stays in Supabase.

If Supabase [pauses the project](deployment.md#if-supabase-pauses-the-demo), resume it the
same way as the demo. Unlike the demo, its data cannot be generated again, so restore
it from a [backup](backups.md#restore-for-real) if it is lost.
