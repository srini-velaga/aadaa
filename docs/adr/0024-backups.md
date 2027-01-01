# 0024 · Nightly backups

Proposed for [RKI-90](https://linear.app/rkive15/issue/RKI-90). Supabase's free plan makes
no backups. The owner chose on 2026-12-24 to make our own nightly copy instead of paying
for Supabase Pro. The steps are in [Backups](../backups.md).

```text
Cloud Scheduler → Cloud Run job: read the database → encrypt → Cloud Storage
```

## Decision

**Only the owner can open a copy.** The job encrypts with a public key, in the
[age](https://age-encryption.org/v1) format. The private key is in the owner's password
manager and one second place, and never in Google Cloud. Whoever takes over the Google
project gets neither the old copies' contents nor the key. The price is that losing both
places makes every copy useless, so each rehearsal asks for the key.

**One file for each table.** The job reads every table that exists, in one transaction, so
a copy is of one moment and a new table cannot be forgotten. It writes CSV in a fixed
order, so a restore can export its result again and compare it byte for byte. The schema
is not in the copy, because the migrations in this repository create it. The copy names
its revision. Without our code, `age` and `tar` still open it.

**Copies are deleted at an age of five days.** The app
[promises](0022-export-and-deletion.md) that a backup keeps deleted data for up to seven.
Google deletes [some time after](https://docs.cloud.google.com/storage/docs/lifecycle) the
age is reached and gives no limit, so two days are left for that. Earlier versions and
[soft delete](https://docs.cloud.google.com/storage/docs/soft-delete), which would keep a
deleted copy for another week, are off.

**Uploaded files are left out.** `import_previews` holds raw CSV files that
[0014](0014-csv-imports.md) deletes after 24 hours. The owner can upload one again.

**Supabase's sign-in tables are not copied,** only the email address of each person. A
copy with authenticator secrets would be worth stealing, and those tables can change
without notice. In the same project nothing is lost, because they are not touched. In a new
project each person sets up an authenticator again, and `make db-reconnect` then moves
their data to the new user. It refuses a user whose email differs or who has no
authenticator yet, as an invitation does.

**A restore opens to nobody until deletions are repeated.** It loads into an empty
database that none of our logins can use yet. `make db-after-restore` from 0022 comes
before creating the logins, so someone who deleted their account is never let back in.
It also removes every [passkey](0036-passkeys.md), because an older copy can allow one that
its owner has removed since.

**One alert covers a failure and a job that never ran:** no success within 25 hours. It
emails the owner every day until it is solved, and names the job and the time, never data. Setting it up before the
first copy proves that the email arrives.

**An empty database is an error.** Otherwise empty copies would replace the good ones
within days, and nobody would notice.

## Access

| Who | Can | Cannot |
| --- | --- | --- |
| Login `finance_backup` | Read the app's tables, for every owner | Change anything, read waiting uploads, or read Supabase's own tables. A view shows it the email addresses only |
| Google account `aadaa-backup` | Read that login's password and add a copy | Read, replace or delete a copy |
| Google account `aadaa-backup-timer` | Start the job | Anything else |

The login bypasses row security, because a copy holds every owner. It sees bank tokens
only as sealed by [0021](0021-linking-a-bank.md), and that key is not in a copy. It exists
only in the Google project of the private environment, so **a restore for another Google
project means linking every bank again,** with
[the bank links given back](../alerts.md#the-bank-token-key-cannot-be-used).

Whoever takes over the job could store a false copy, because a public key proves nothing
about the sender. So look at the balances after a real restore.

## What was measured

On 2026-12-24, with made-up data on a local computer:

| Test | Result |
| --- | --- |
| Two owners with rows in every table: copy, delete one owner, disconnect a bank, lose the tables, restore | Accounts, balances, transactions and sign-ins equal the copy. The owner and the bank link are gone again |
| 20,389 rows on Supabase's database image 17.6, as its administrator | Copy 0.4 seconds, 0.6 MB. Restore 0.7 seconds. Every table equal |
| Data lost | What changed after the copy. At most a day while the job works |

In the private environment, on 2026-12-25 (UTC) and with made-up data: Google's email about
the missing backup arrived, and so did the one that said it was over after the first copy.
The owner restored that copy on their own computer with their own key within an hour of it
being made. Every table was equal. How long the restore itself took was not noted. The
timer made its first copy on time, at 07:10 UTC.

On 2027-01-01 the first copy was gone, and the oldest of 13 was five days and three hours
old. Google does not delete at a fixed hour: on 2026-12-30 the first copy was still there, 13
hours after it turned five days old.

## Cost

Checked on 2026-12-24. The job uses about a minute a night, which is in the free allowance
of [Cloud Run](https://cloud.google.com/run/pricing), and one of three free
[Cloud Scheduler](https://cloud.google.com/scheduler/pricing) jobs. The bucket is in
`us-east1`, one of three regions with 5 GB of free
[storage](https://cloud.google.com/storage/pricing). The password is one more secret
version. [Six are free](https://cloud.google.com/secret-manager/pricing) for all projects
together, and each one beyond that costs about USD 0.06 a month.
Google plans to
[charge for alerts](https://cloud.google.com/products/observability/pricing) from September
2027 at the earliest, about USD 0.35 a month for this one.

## Alternatives

- **`pg_dump`.** It would tie the job to a matching PostgreSQL client. A data-only dump
  cannot be compared after the restore without extra code either.
- **A key in Secret Manager.** One Google account would then hold the copies and the key.
- **An external service that expects a nightly signal.** It is more independent of Google,
  but one more account for the owner.
- **Longer copies.** They would break the promise about deleted data.

## Consequences

- If backups fail and nobody reacts for five days, no copy is left.
- The job holds a whole copy in memory. With 512 MB that is enough for the alpha. If it
  runs out, the job fails and the email arrives.
- A migration that a copy needs must stay in the repository.

## Rollback

There is no migration. To stop the backups, delete the Cloud Scheduler job and the alert.
The copies expire by themselves. To remove the login, run
`DROP SCHEMA finance_backup CASCADE;` and then the loop in
[Backups](../backups.md#set-the-damaged-tables-aside) with its name only.
