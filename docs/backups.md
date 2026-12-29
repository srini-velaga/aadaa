# Backups

Every night at 07:10 UTC a small job copies the private database, encrypts the copy and
stores it in the private Google project. The reasons are in
[ADR 0024](adr/0024-backups.md).

The setup, both emails and a [rehearsal](#rehearse-a-restore) ran on the real services on
2026-12-25, with made-up data. **A real restore has only been tried on a local computer,**
also with Supabase's own database image.

| Question | Answer |
| --- | --- |
| What is in a copy | Every table of the app, and the email address behind each sign-in |
| What is left out | Uploaded files that wait for a decision, passwords, authenticators, passkeys and sessions. A copy lists which passkeys were allowed, and a restore [removes that list](#restore-for-real) |
| How long is it kept | Deleted at an age of five days. Google may take a little longer, so we promise seven |
| What can be lost | Everything entered since the last copy, normally up to a day |
| Who can open it | Only whoever has the private key. The job and Google do not |

## Set it up

Do this once, after step 5 of [Private environment](private-environment.md) and before any
real data. An empty database is refused, so one person must already have access.

**1. The key.** On your computer, in the clone that holds `.env.private`:

```sh
git pull && make setup
make backup-key
```

It shows a private key, a line that starts with `AGE-SECRET-KEY-1`, and waits. Save that line
in your password manager, copy it again from there, paste it into the terminal and press
Enter. Nothing appears when you paste. It then shows the public key, which starts with
`age1`. Each run makes a new pair, so after a failed try delete the key you saved.

Keep the private key in a second place too, such as a printed page. If both are lost, no copy
can ever be opened. Never put it in Google Cloud. The public key is safe to share.

**2. The login.** Add `BACKUP_DB_PASSWORD=` to `.env.private`, with a password from
`openssl rand -hex 24`. Then run:

```sh
make db-backup ENV_FILE=.env.private
```

**3. The job.** In Cloud Shell, choose the project first. The second line must print the
ID of your private project, never `aadaa-demo`.

```sh
export CLOUDSDK_CORE_PROJECT=YOUR_PRIVATE_PROJECT
gcloud projects describe "$CLOUDSDK_CORE_PROJECT" --format 'value(projectId)'
```

Paste the backup password when it waits. It will not appear on screen.

```sh
read -rs PASSWORD
printf %s "$PASSWORD" | gcloud secrets create backup-db-password --data-file -
unset PASSWORD
cd ~/aadaa && git pull
sh infrastructure/deploy-backup.sh PROJECT_ID POOLER_HOST PROJECT_REF PUBLIC_KEY YOUR_EMAIL
```

If it stops because a new account does not exist yet, wait a minute and run the last line
again. It is safe to repeat. Afterwards, delete the `BACKUP_DB_PASSWORD` line from
`.env.private`, so that only the job has it.

**4. The email.** No copy exists yet, so Google must now tell you that one is missing.
Wait for that email, which should take less than half an hour. **If it does not come, stop
here,** because you would not hear about a real failure either.

Then make the first copy, and check that it is listed:

```sh
gcloud run jobs execute aadaa-backup --region us-east5 --wait
gcloud storage ls -l "gs://$CLOUDSDK_CORE_PROJECT-backups"
unset CLOUDSDK_CORE_PROJECT
```

A second email must now say that the problem is over. If it does not come within an hour,
the alert cannot see your copies, and a real failure would look the same. Stop and fix
that first.

**5. A rehearsal,** as below.

Run `deploy-backup.sh` again to change the email address, and after a change to
`database/backup.py` or the alert. Keep the public key the same, or note which key opens
which copy.

## Download a copy

In Cloud Shell, list the copies and choose one. The time in each name is UTC.

```sh
gcloud storage ls "gs://YOUR_PRIVATE_PROJECT-backups"
cd ~ && gcloud storage cp "gs://YOUR_PRIVATE_PROJECT-backups/FILE" .
cloudshell download FILE
```

When the file is on your computer, delete the one in Cloud Shell, which would stay there:

```sh
rm ~/FILE
```

## Rehearse a restore

Do this before the first real data goes in, and again every few months. It uses a
throwaway database on your computer and touches nothing online. Docker must be running.

[Download the newest copy](#download-a-copy). Then, in the clone on your computer:

```sh
git pull && make setup
docker run --rm -d --name aadaa-rehearsal -e POSTGRES_PASSWORD=rehearsal \
    -p 127.0.0.1:55432:5432 postgres:17-alpine
printf '%s\n' POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_DB=postgres \
    POSTGRES_USER=postgres POSTGRES_PASSWORD=rehearsal > .env.rehearsal
make db-restore ENV_FILE=.env.rehearsal COPY="$HOME/Downloads/FILE"
```

If Docker on a Mac cannot find `docker-credential-desktop`, run
`export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"` and try again.

The restore asks for the private key, so this also proves that you still have it. It must end with
**Every table matches the copy.** Write the time it took and the age of the copy into
ADR 0024. Then remove everything, because the copy holds real data:

```sh
docker stop aadaa-rehearsal
rm .env.rehearsal ~/Downloads/FILE
```

## When the email arrives

Copies are deleted after about five days, also when no new ones arrive. So act the same
day. In Cloud Shell:

```sh
gcloud run jobs executions list --job aadaa-backup --region us-east5 \
    --project YOUR_PRIVATE_PROJECT
gcloud logging read 'resource.type="cloud_run_job"' --limit 40 --freshness 2d \
    --format 'value(textPayload)' --project YOUR_PRIVATE_PROJECT
```

- **Cloud Run was stopped by the [spend cap](deployment.md#stop-at-a-fixed-amount):** Google
  emails that too. Find out what used so much, then lift the cap. Wait up to an hour and
  make a copy by hand.
- **The database has no owners:** the data is gone. Download the newest copy at once and
  restore it.
- **It could not connect:** check in the dashboard whether Supabase
  [paused the project](deployment.md#if-supabase-pauses-the-demo).
- **No execution is listed:** look at `aadaa-backup-nightly` in Cloud Scheduler.

After the fix, make a copy:

```sh
gcloud run jobs execute aadaa-backup --region us-east5 --wait --project YOUR_PRIVATE_PROJECT
```

## Restore for real

A restore needs an empty place. Use the same project if Supabase still works and only the
data is wrong. Use a new one if the project is gone.

1. **Stop new changes.** Pause the backup, so that it cannot store damaged data:

   ```sh
   gcloud scheduler jobs pause aadaa-backup-nightly --location us-east4 \
       --project YOUR_PRIVATE_PROJECT
   ```

   If the [bank worker](bank-updates.md) is set up, turn it off too:

   ```sh
   cd ~/aadaa && sh infrastructure/bank-updates.sh off YOUR_PRIVATE_PROJECT
   ```
2. **[Download a copy](#download-a-copy)** from before the damage. On your computer, run
   `git pull && make setup`.
3. **Make room.** In the same project, run the SQL under
   [Set the damaged tables aside](#set-the-damaged-tables-aside).

   For a new project, first save what [Repeat deletions](#repeat-deletions) and
   [Banks that the copy does not know](#banks-that-the-copy-does-not-know) print in the old
   one, with `public` in place of `damaged`. Then pause the old project, because the
   free plan allows only two active ones. Follow step 1 of
   [Private environment](private-environment.md) and put the new address and password into
   `.env.private`.
4. **Load the copy.** `make db-restore ENV_FILE=.env.private COPY="$HOME/Downloads/FILE"`. It
   loads everything or nothing, and compares every table with the copy.
5. **Delete again what was deleted since.** This has to come before step 6, because until
   then nobody can sign in. Run the SQL under [Repeat deletions](#repeat-deletions) and
   pass on what it prints:

   ```sh
   make db-after-restore ENV_FILE=.env.private OWNERS="ID ID" CONNECTIONS="ID ID"
   ```

   It also removes every passkey, because the copy can hold one that was removed since, for
   example on a lost phone. People sign in with their codes and set up a new one. In the
   same project, they first remove the old one, which is shown as not finished.

   Then follow
   [Banks that the copy does not know](#banks-that-the-copy-does-not-know).

   Keep these IDs until the clean-up. If the old database cannot be reached any more, take
   them from the worker's log. It misses requests from the last minutes:

   ```sh
   gcloud logging read '"Erased owner" OR "Consent withdrawn for connection"' \
       --freshness 8d --project YOUR_PRIVATE_PROJECT
   ```
6. **Create the logins again.** Put a new `BACKUP_DB_PASSWORD` into `.env.private` and
   keep the other passwords. Leave out `db-worker` if bank updates were never set up. If
   one of the three stops, run only that one and the ones after it again.

   ```sh
   make db-private db-worker db-backup ENV_FILE=.env.private
   ```

   Run `make db-usage ENV_FILE=.env.private` too if you print the
   [usage numbers](adr/0032-usage.md) or the [costs](adr/0033-costs.md).

   In Cloud Shell, store the new password and then delete its line from the file:

   ```sh
   read -rs PASSWORD
   printf %s "$PASSWORD" | gcloud secrets versions add backup-db-password --data-file - \
       --project YOUR_PRIVATE_PROJECT
   unset PASSWORD
   ```

   The job uses it from its next run. Destroy the old version, which has the lower number,
   because Google counts it too:

   ```sh
   gcloud secrets versions list backup-db-password --project YOUR_PRIVATE_PROJECT
   gcloud secrets versions destroy NUMBER --secret backup-db-password \
       --project YOUR_PRIVATE_PROJECT
   ```

   In the same project, also restart the API. Its open connections still belong to the
   login that was removed:

   ```sh
   gcloud run services update aadaa-api --region us-east5 \
       --update-env-vars "RESTARTED=$(date +%s)" --project YOUR_PRIVATE_PROJECT
   ```

   Do the same for every other service that Cloud Run lists for this project.
7. **Only in a new project:** point everything at it. In Cloud Shell, with the new values
   and the same public key as before:

   ```sh
   cd ~/aadaa && git pull
   sh infrastructure/deploy-api.sh PROJECT_ID POOLER_HOST PROJECT_REF PUBLISHABLE_KEY
   sh infrastructure/deploy-backup.sh PROJECT_ID POOLER_HOST PROJECT_REF PUBLIC_KEY YOUR_EMAIL
   change() { sh infrastructure/vercel.sh env update "$1" --value "$2" \
       --environment production --yes --project aadaa-private; }
   change SUPABASE_ISSUER https://PROJECT_REF.supabase.co/auth/v1
   change SUPABASE_PUBLISHABLE_KEY PUBLISHABLE_KEY
   sh infrastructure/deploy-web.sh aadaa-private https://WEBSITE_ADDRESS
   ```

   The website keeps using the old project if you skip the two `change` lines, and the
   script cannot see that. Deploy the bank worker again too, if there is one. If you use the
   [robot check](private-environment.md#robot-check), do its step 3 in the new project.

   Then, for one person at a time, create their user, stay in touch while they sign in and
   set up an authenticator, and run:

   ```sh
   make db-reconnect ENV_FILE=.env.private COPY="$HOME/Downloads/FILE" USER_ID=THEIR_NEW_ID
   ```

   It finds their data by the email address in the copy. Use this instead of
   `make db-invite`, which would give them an empty set of accounts.
8. **Let the deletions finish.** Turn the bank worker on again, with `on` instead of `off`
   in the command of step 1. After a few minutes, this must answer 0 in Supabase's SQL
   editor:

   ```sql
   SELECT count(*) FROM erasures WHERE erased_at IS NULL;
   ```

   Until then, a new copy would keep the deleted data for another week. The bank worker
   does the deleting. If it was never set up and the answer is not 0, set it up first.
9. **Check it.** Sign in, and compare a few balances with what you know. If this copy is
   damaged too, [try another one](#try-another-copy). Otherwise resume
   the backup and make a copy:

   ```sh
   gcloud scheduler jobs resume aadaa-backup-nightly --location us-east4 \
       --project YOUR_PRIVATE_PROJECT
   gcloud run jobs execute aadaa-backup --region us-east5 --wait --project YOUR_PRIVATE_PROJECT
   ```
10. **Clean up.** What people deleted is still in the downloaded file, the set-aside tables
    and the old project.
    - Delete the file now, and at the latest seven days after the date in its name. In a
      new project, everyone has to reconnect before that, because later copies cannot name
      the email address of someone who has not.
    - Within seven days of the restore, run `DROP SCHEMA damaged CASCADE;` in the project
      that you restored into, if it has that schema. Do the same for `damaged_1` and so on.
    - Delete the old project if you made a new one.

Someone who was invited after the copy has to be invited again, and their entries are lost.
A bank that was linked after the copy is not in it. Linking it again uses another of
Plaid's ten free connections, and its owner has to
[end the old access](#banks-that-the-copy-does-not-know) themselves.

A month of [costs](adr/0033-costs.md#a-month-that-is-over) that was saved after the copy has to
be saved again. A deletion that is repeated can count its banks for one month too many.

### Set the damaged tables aside

Run this in Supabase's SQL editor. It deletes no financial data. It removes our logins,
so the API and the worker stop working until step 6.

```sql
DROP SCHEMA IF EXISTS finance_auth, finance_sync, finance_backup, finance_costs CASCADE;
DO $$
DECLARE login text;
BEGIN
    FOR login IN SELECT rolname FROM pg_roles WHERE rolname IN
        ('finance_private', 'finance_worker', 'finance_webhooks', 'finance_backup',
         'finance_usage')
    LOOP
        -- Supabase's administrator may only do the rest as a member.
        EXECUTE format('GRANT %I TO %I', login, current_user);
        EXECUTE format('DROP OWNED BY %I', login);
        EXECUTE format('DROP ROLE %I', login);
    END LOOP;
END $$;
ALTER SCHEMA public RENAME TO damaged;
CREATE SCHEMA public;
GRANT USAGE ON SCHEMA public TO PUBLIC;
```

### Repeat deletions

```sql
SELECT 'OWNERS="' || coalesce(string_agg(owner_id::text, ' '), '') || '"'
FROM damaged.erasures
UNION ALL
SELECT 'CONNECTIONS="' || coalesce(string_agg(id::text, ' '), '') || '"'
FROM damaged.provider_connections WHERE withdrawn_at IS NOT NULL;
```

### Banks that the copy does not know

The app cannot end the access to a bank that was linked after the copy. This lists them:

```sql
SELECT later.institution_name, users.email, later.id, later.source_id
FROM damaged.provider_connections later
LEFT JOIN damaged.identities person ON person.owner_id = later.owner_id
LEFT JOIN auth.users users ON users.id = person.subject
WHERE later.revoked_at IS NULL AND later.access_ended_at IS NULL
    AND NOT EXISTS (SELECT FROM public.provider_connections c WHERE c.id = later.id);
```

For a new project, leave out the last line, because the old one cannot see the copy. After
loading the copy, cross out each `id` that `SELECT id FROM provider_connections;` finds in
the new project. The same bank can be there twice, so do not compare names.

Ask each person to end aadaa's access to that bank at [my.plaid.com](https://my.plaid.com)
before they link it again. Someone without an email address has deleted their account. Plaid's
support can find that access by its `source_id`.

### Try another copy

Repeat step 1. Move the first set-aside tables out of the way, so that nothing is lost:

```sql
ALTER SCHEMA damaged RENAME TO damaged_1;
```

Use `damaged_2` for a third copy, and so on. Then start again at step 2 with the other
copy. Follow the steps for the same project, also if you made a new one before. There,
repeat `make db-reconnect` for each person with the new file, and skip the rest of step 7.

In step 5, pass the IDs from the first time together with the new ones, because the first
copy may not have held every deletion.
