# Deployment guide

How to put the demo online with made-up data. These steps first ran against real
accounts on 2026-12-24. The reasons behind the setup are in
[ADR 0012](adr/0012-hosting.md) and [ADR 0054](adr/0054-publishing-the-demo.md).

The demo is at https://aadaa-seven.vercel.app.

```text
Browser → Vercel (web app) → Cloud Run (API) → Supabase (PostgreSQL)
```

## Cost

Expected: USD 0 a month. Limits checked on 2026-12-24.

| Service | Free allowance | If you go over |
| --- | --- | --- |
| [Vercel Hobby](https://vercel.com/docs/plans/hobby) | 1 million requests, 100 GB | The site pauses. No bill |
| [Cloud Run](https://cloud.google.com/run/pricing) | 2 million requests, 180,000 vCPU-seconds | Billed to your card |
| [Artifact Registry](https://cloud.google.com/artifact-registry/pricing) | 0.5 GB of images | About USD 0.10 per GB |
| [Supabase Free](https://supabase.com/pricing) | 500 MB, 5 GB of traffic, 2 active projects | Restricted. No bill |

Google needs a card. The API is limited to one instance, so even constant traffic all
month would cost roughly USD 60 plus network traffic. A
[spend cap](#stop-at-a-fixed-amount) stops it at about USD 5.

Hobby is for personal, non-commercial use. Check Vercel's
[terms](https://vercel.com/legal/terms) again before inviting real users.

## Secrets

Never put a password in chat, a commit, an issue or a Vercel setting.

| Secret | Where it goes |
| --- | --- |
| Supabase database password | Your password manager, `.env.demo` on your computer, and Secret Manager as `demo-admin-password` |
| Demo login password | `.env.demo`, and Secret Manager as `demo-db-password` |
| Supabase CA certificate (public) | A file on your computer, and Secret Manager as `supabase-ca` |
| Plaid Sandbox client ID and secret | `.env.plaid` on your computer. The demo never needs them |

Git ignores `.env.demo` and `.env.plaid`.

A later environment for real users also needs these, in its own Secret Manager and for
the API and the worker only. See [ADR 0021](adr/0021-linking-a-bank.md) before the first
one is used.

| Secret | Where it goes |
| --- | --- |
| Plaid client ID and secret | Your password manager, and Secret Manager as `plaid-client-id` and `plaid-secret`. The webhook receiver needs them too |
| Key that seals bank tokens | Only in Google Cloud KMS, as `bank-tokens`. The [setup](bank-updates.md) creates it, and nobody can copy it. If it is destroyed, every bank must be linked again |

## 1. Supabase

1. Create a project named `aadaa-demo` in East US (Ohio), `us-east-2`. The API and web
   app run in nearby regions. Let Supabase generate the database password and save it.
2. If the form offers **Automatically expose new tables**, clear it.
3. Open the **Data API** integration and turn **Enable Data API** off.
4. In **Database Settings → SSL Configuration**, turn on **Enforce SSL on incoming
   connections** and download the certificate.
5. Select **Connect** and copy the **Session pooler** host and user. The user looks
   like `postgres.abcdefghijkl`. The part after the dot is the project ref.

Use the session pooler on port 5432. The direct address needs IPv6 on the free plan.

## 2. Tables, sample data and the demo login

Run this on your computer from a clone where `make setup` has worked. Generate the
demo password with `openssl rand -hex 24`. Create `.env.demo`:

```sh
POSTGRES_HOST=aws-0-us-east-2.pooler.supabase.com
POSTGRES_PORT=5432
POSTGRES_DB=postgres
POSTGRES_USER=postgres.PROJECT_REF
POSTGRES_PASSWORD=
DEMO_DB_PASSWORD=
PGSSLMODE=verify-full
PGSSLROOTCERT=/full/path/to/prod-ca-2021.crt
```

Then run:

```sh
chmod 600 .env.demo
make db-migrate db-seed db-demo ENV_FILE=.env.demo
```

`db-demo` creates the read-only login and removes the access that Supabase's API
roles get by default. It refuses to run twice. To change the password later, run
`ALTER ROLE finance_demo_reader PASSWORD '…'` as the administrator and add a new
version of the secret.

A database seeded before 2026-12-25 shows names such as "Synthetic checking 101". Run
`make db-rename-samples ENV_FILE=.env.demo` once to replace them. It changes only the
names of sample rows.

When the [sample year](../database/history.py) changes, run
`make db-update-samples ENV_FILE=.env.demo` to replace the stored one. It needs no
migration and can run before or after the new API is deployed. It changes only the sample
transactions, balances and holdings, all at once, and a repeated run changes nothing. For
the hosted demo, [the release](#updates) does this once you approve it. The
website is live before that, so it must not promise figures that only the new sample has.

## 3. Google Cloud

In the [console](https://console.cloud.google.com), create a billing account and a
project, then set a [spend cap](#stop-at-a-fixed-amount). Project IDs are unique across
Google, so yours may differ from `aadaa-demo`.

Open Cloud Shell, upload the certificate with its **Upload** menu, and run this once.
Paste the demo password when it waits. It will not appear on screen.

```sh
export PROJECT=aadaa-demo REGION=us-east5
gcloud config set project "$PROJECT"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
    secretmanager.googleapis.com
gcloud artifacts repositories create aadaa --repository-format docker \
    --location "$REGION"
gcloud iam service-accounts create aadaa-api
gcloud secrets create supabase-ca --data-file "$HOME/prod-ca-2021.crt"
read -rs PASSWORD
printf %s "$PASSWORD" | gcloud secrets create demo-db-password --data-file -
unset PASSWORD
for secret in supabase-ca demo-db-password; do
    gcloud secrets add-iam-policy-binding "$secret" \
        --member "serviceAccount:aadaa-api@$PROJECT.iam.gserviceaccount.com" \
        --role roles/secretmanager.secretAccessor
done
git clone https://github.com/srini-velaga/aadaa.git
```

If a command says that a new account or API does not exist yet, wait a minute and run
it again. For the password, repeat all three lines from `read` to `unset`.

Then deploy the first version. [Later ones](#updates) come from GitHub.

```sh
cd ~/aadaa
sh infrastructure/deploy-api.sh PROJECT_ID POOLER_HOST PROJECT_REF
```

The script uses region `us-east5`. If you exported another `REGION` above, export it
again in each new Cloud Shell session.

The script builds the image, deploys it, checks `/health` and reads the demo account.
It ends with the address for Vercel. Use `/health` from outside. Cloud Run answers
`/healthz` with its own 404, because it [reserves some paths ending in z](https://docs.cloud.google.com/run/docs/known-issues).

### Updates

GitHub publishes each later version. Set this up once:

1. In Cloud Shell, run `sh ~/aadaa/infrastructure/setup-github-deploy.sh PROJECT_ID`. It asks
   for the database password and tries it before it is stored. Its last line has the address
   for `PROVIDER` in the [workflow](../.github/workflows/deploy-demo.yml). In a copy of this
   repository, also change the numbers at the top of the script.
2. On GitHub, open **Settings → Environments** and create `demo`. Add yourself under
   **Required reviewers**, leave **Prevent self-review** off, and allow only the branch
   `main`. Without this, versions are published without asking you.

After a merge that changes the API, **Deploy the demo's API** under **Actions** tries the new
version and then waits. Open the run, select **Review deployments**, then `demo` and
**Approve and deploy**. This migrates the database, so nothing has to run on your computer.
If a newer version is waiting too, approve only that one.

To publish main again, select **Run workflow** there and leave the box empty.

`deploy-api.sh` still works if GitHub does not. Migrate first with
`make db-migrate ENV_FILE=.env.demo`, and afterwards send the visitors over with
`gcloud run services update-traffic aadaa-api --region us-east5 --to-latest`.

### Stop at a fixed amount

A [spend cap](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps) stops
Cloud Run in one project when its costs of the month reach an amount. Set one for each
project:

1. In [Billing](https://console.cloud.google.com/billing), open **Budgets & alerts** and
   select **Create new budget**.
2. Select **Spend cap enforcement**, then the project and the service **Cloud Run**.
3. Enter USD 5 for the demo or USD 20 for the private environment. Google counts list
   prices and ignores the free allowance, so a much lower amount could stop normal use.

The list must then show the cap as **Configured**. At the amount, the API answers with
`5xx` errors and the pages cannot load data. The cap itself deletes nothing. Cloud Run
starts again on the first of the next month, or up to an hour after you lift the cap by
editing it. A lifted cap does not stop anything again that month unless you raise the
amount.

The cap is not instant, so the bill can end slightly above the amount. It does not cover
images, secrets, schedules, storage or logs. Add a USD 5
[budget alert](https://docs.cloud.google.com/billing/docs/how-to/budgets) for the whole
project too, which sends email and stops nothing.

Do not stop costs by turning off billing for a project. Google
[warns](https://docs.cloud.google.com/billing/docs/how-to/disable-billing-with-notifications)
that its resources may be deleted for good. That could include the secrets and the backups.

## 4. Vercel

1. Import the GitHub repository and set **Root Directory** to `apps/web`.
2. Add these environment variables for Production:
   - `API_BASE_URL`: the address the script printed.
   - `ENABLE_EXPERIMENTAL_COREPACK`: `1`, so that Vercel uses the pinned pnpm.
   - `SIGN_IN_URL`, only once there is a private site: its sign-in page, such as
     `https://YOUR_PRIVATE_SITE/sign-in`. The homepage then links to it, so anyone can
     find that address. Without it, or with any other kind of address, the homepage has no
     sign-in link. If you add or change it later, redeploy. It is only a link: the
     two sites still share nothing.
3. Deploy. The first build can fail on Vercel's newer default Node version.
4. In **Settings → Build and Deployment**, set **Node.js Version** to 24.x. Then
   redeploy. [vercel.json](../apps/web/vercel.json) keeps the functions in Cleveland
   (`cle1`), near the API.

Under **Environment Variables**, keep **Enable access to System Environment Variables**
selected. The build uses Vercel's `VERCEL` variable to hide the `/preview` pages, and a
shared link needs the site's address to show its image. If you change this setting,
redeploy.

Add no database setting here. Every push to main then updates the site. Other branches
are not built, because each preview counts toward Hobby's
[100 deployments a day](https://vercel.com/docs/limits). Once they are used up, updates
to the site are refused too. Vercel reads this rule in `vercel.json` from the pushed
branch, so a branch from before it needs an update from main first.

## Check it

- The homepage opens at the site's address, and **Try the demo** opens Overview.
- Overview shows net worth and Trends shows spending, so the website reaches the API.
- `API_ADDRESS/health` returns 200.
- `API_ADDRESS/v1/accounts` returns 401.
- `API_ADDRESS/v1/demo/overview` returns data.
- `/preview/charts` on the site returns 404.

## If Supabase pauses the demo

A free project [can pause](https://supabase.com/docs/guides/platform/free-project-pausing)
after seven days with little activity. The site stays up and shows its balances as
unavailable. Supabase emails you about a week before, and again when it pauses.

**To recover:** open the project in the Supabase dashboard and select **Resume
project**. The data and settings come back, and nothing needs deploying again. You
have one year to do this. If it was removed, repeat steps 1 and 2 with a new project,
because all of its data is generated.

**To avoid it for free:** when the warning arrives, open the project in the dashboard
or use the demo a few times. Supabase says a few requests a day are usually enough,
without a guarantee. Its pages do not say whether scheduled requests count, so none
are set up. Supabase Pro never pauses.

## Rollback

- **The demo's API:** in **Actions → Deploy the demo's API**, select **Run workflow**, tick
  **Send visitors to the version before this one** and run it. It needs no approval, goes
  back one version and leaves the database as it is. The next change of the API is published
  as usual.
- **Any API, by hand:** list versions with
  `gcloud run revisions list --service aadaa-api --region us-east5`, then run
  `gcloud run services update-traffic aadaa-api --region us-east5 --to-revisions NAME=100`.
  Before the next deployment run the same command with `--to-latest`.
- **Web:** use **Instant Rollback** on the Vercel project.
- **Database:** `make db-rollback` always acts on the local database. Fix the demo with
  a new migration, or create it again from step 1.
- **Sample data:** it stays when the API goes back, and both versions must work with it.
  Reverting the commit alone mixes old and new balances, so correct the sample in a new one.
- **Take the API offline:**
  `gcloud run services delete aadaa-api --region us-east5`.

## A later environment for real users

Follow [Private environment](private-environment.md). It never reuses a project or password
of the demo. Deleting an account needs the [bank worker](bank-updates.md) to run, and every
restored backup needs the steps in [ADR 0022](adr/0022-export-and-deletion.md). GitHub
cannot publish to it.

### Invite someone

Until they set up an authenticator, anyone who can read their email could do it first.
So arrange a time and create their user under **Authentication → Users** with **Create new
user**, a random password that nobody keeps, and **Auto Confirm User**. Send them to
`/sign-in` on the private site and stay in touch until they see **You’re ready**. If
no code arrives, it may be in their spam folder. They should stop there, as the page tells
them, because opening a page without access signs them out and says "You don't have access
yet". Then check in the SQL editor that the account has only the authenticator they just
added:

```sql
SELECT u.email, f.friendly_name, f.factor_type, f.status, f.created_at
FROM auth.users u LEFT JOIN auth.mfa_factors f ON f.user_id = u.id
WHERE u.id = 'USER_ID';
```

Only then give them access, with the same ID. It lists the authenticators again and asks
first. Without this a session opens no data.

```sh
make db-invite ENV_FILE=.env.private USER_ID=USER_ID
```

Go on only once it prints "They can use the app now." Any answer but `yes` changes nothing.
They may have to sign in again, which now opens Overview. Ask them to open the profile
button, then **Settings**, **Sign-in methods** and **Add a backup**.

### Reset a lost authenticator

Only for someone who has no backup. A person with a backup signs in with it and
removes the lost one. The reasons are in [ADR 0020](adr/0020-authenticator-setup.md).

1. Phone or video call them, using contact details you had before the request. Never
   act on an email or message alone, because whoever has their mailbox can send one.
2. Check that it is them and that only they can read their email. If not, stop. After
   the reset, their mailbox is the only protection until they finish step 5.
3. Copy their user ID from **Authentication → Users**. Run the query above and check that
   the email is theirs. Then run this with the same ID. It removes their authenticators
   and passkeys, signs them out everywhere, and removes a password that a thief may have set:

   ```sql
   BEGIN;
   DELETE FROM auth.mfa_factors WHERE user_id = 'USER_ID';
   DELETE FROM auth.webauthn_credentials WHERE user_id = 'USER_ID';
   DELETE FROM auth.sessions WHERE user_id = 'USER_ID';
   UPDATE auth.users SET encrypted_password = NULL WHERE id = 'USER_ID';
   COMMIT;
   ```

4. Run the query again. It should show their email and no authenticator.
5. Stay on the call while they sign in, set up a new authenticator and add a backup.
   Run the query once more and check that it lists only those two.

`make check-private` tries all four with a test user. On 2026-12-24 it ran the
`DELETE` statements for authenticators and sessions on the real project as the same
administrator. The one for passkeys has not run there yet. The old session ended at once and the test user could set up again. The
whole procedure with a person has not been tried.
