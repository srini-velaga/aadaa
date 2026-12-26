# 0014 · CSV imports with preview and undo

Proposed for [RKI-55](https://linear.app/rkive15/issue/RKI-55), the storage and API
part of [RKI-17](https://linear.app/rkive15/issue/RKI-17). Imported rows join the
ledger from [0009](0009-ledger-storage.md) and follow its signs.

## Three steps

| Request | Effect |
| --- | --- |
| `POST /v1/imports/preview` | Checks a file and keeps it. Returns usable rows, rejected rows and possible duplicates. Adds no transaction |
| `POST /v1/imports/{id}/confirm` | Adds the chosen rows as one batch, all or none, and deletes the file |
| `DELETE /v1/imports/{id}` | Cancels a preview, or undoes a confirmed batch |

`GET /v1/imports` lists confirmed batches, so that an old one can still be undone. An
import goes into one manual account that is not archived. Balances do not change,
because the owner enters those separately.

Signed-in owners do this on `/transactions/import`
([RKI-108](https://linear.app/rkive15/issue/RKI-108)). The browser reads the file to offer
its columns, and sends the original bytes only once they are chosen. It keeps the file in memory, so that after a 409 it can send it again and say why.
Decisions stay for rows that read the same as before. When the answer to a confirmation is
lost, the page looks for the import in the list before it checks the file again or cancels,
because its rows would look like duplicates and cancelling would undo them. The public demo has no upload.

## What a file must look like

UTF-8 text separated by commas, at most 1,000,000 bytes and 5,000 rows, with column
names in its first row. The owner names the date and merchant columns and where the
amounts are, in one column or in two. Each name must appear exactly once. They also choose
two things that a file cannot tell us:

- **The date format:** `YYYY-MM-DD`, `MM/DD/YYYY` or `MM/DD/YY`. Day-first dates are
  left out because the app is for US accounts, and `03/04/2026` would be ambiguous.
- **The sign**, with one amount column: whether a plain number is money in or money out. Card files often list
  purchases as positive. The preview returns both totals, so that a wrong choice shows.

Amounts can have a sign, brackets for negatives, a dollar sign and thousands commas. An
amount with more decimals than its currency uses is rejected and never rounded, because
`1.234` could mean 1,234. Zero, future dates and dates before 1900 are rejected too.

**With two columns,** one for money out and one for money in, the column decides the sign and
none is asked for ([RKI-116](https://linear.app/rkive15/issue/RKI-116)). Every row needs an
amount in exactly one of them. A zero in the other counts as empty. A row with both,
neither, or a minus sign or brackets in either is rejected, because it is not clear what the
bank meant. All other rules are the same.

**An apostrophe before a formula sign** in a merchant's name, as in `'=1+1`, is removed. Our
own downloads ([0022](0022-export-and-deletion.md)) and other programs add it so that a
spreadsheet does not run the text. Every file that we write adds it again.

A row that does not fit is returned with its line number and reasons, without its
values. Two kinds of damage can look like a good row:

- **A stray quote joins several lines.** Every row therefore names its last line, and a
  usable row that spans lines needs the owner's choice. A quote that never closes, or that
  joins the column names to a row, rejects the whole file, because rows would be lost.
- **An amount such as `2,500.00` without quotes** reads as 2. A whole number of up to three
  digits is rejected when the next value starts with exactly three digits and then ends, or
  has cents or a short suffix such as `CR`. In the file, quote the amount if it was 2,500.00,
  or write 2.00 if it was 2. A spare comma at the end of a row is accepted only when every
  complete row has it.

## How much one person can store

Every page reads the whole ledger, and everyone shares one database and one small server
([RKI-159](https://linear.app/rkive15/issue/RKI-159)). So `finance_api/storage.py` limits
what a person can add by hand. The numbers are far above what a household has.

| What | Limit |
| --- | --- |
| Transactions from all uploads, undone ones included, because their rows are kept | 50,000 |
| Files that wait to be confirmed | 10 |
| Accounts added by hand, archived ones included | 200 |
| Balances entered by hand, corrections included | 20,000 |
| Requests to export, download, disconnect or delete, before the code | 30 an hour |

What goes over is refused with 422 and the type `limit_reached`, and nothing is saved. An
upload is already refused at its preview, counting only the rows that are not possible
duplicates. **Bank updates have no limit** and count toward none, so a bank is never cut off
halfway. The number of banks is limited instead ([0029](0029-free-bank-links.md)).

## Suggestions

Nothing is guessed when saving: the API refuses a request without a format, or
without a sign for one amount column.
The page only fills in its form with what the file makes clear, marks it as suggested and
shows how the first rows would be read
([RKI-115](https://linear.app/rkive15/issue/RKI-115)). This happens in the browser, by fixed
rules without AI. What is not clear stays empty.

- **Date and merchant:** most of a column's values must be dates or text. Its name decides
  between several, and the values alone do when only one fits. With two dates it is the
  posted one, as the ledger keeps, unless some rows lack it.
- **One amount column:** the column that is plainly called Amount, or else the only one with amounts
  besides a balance or a number such as a reference. A name that speaks of debits, credits
  or a balance is never suggested. Amounts are read in the account's currency. None is
  suggested when a code such as USD in its name, or a Currency column, gives another one.
  After a change to an account of another kind or currency the page suggests the amount
  columns again, unless the owner chose one, and asks for the sign again.
- **Two amount columns:** where one is not clear, and exactly one name speaks of debits or
  withdrawals, one of credits or deposits, and most rows have an amount in one of them.
- **Date format:** only when the whole file could be read and every date fits the same one.
- **Sign:** never filled in. The page gives a reason, such as “Most amounts are positive, and
  this is a card”, and a button to agree. Another amount column asks again. When no amount
  is negative it suggests nothing and says so, even if another column tells debits from
  credits, because one sign then has to fit every row.

A name above two columns, columns without a name, rows that don't line up with the names
and a file that starts with a transaction are explained before anything is sent. The rules
for single values are written twice, in Python and in
[read-values.ts](../../apps/web/app/components/csv-import/read-values.ts). A change to one
needs the other, but the API's check decides. The tests use made-up files in the layouts of
Chase, Discover, American Express, Apple Card, Bank of America, Capital One and Wells Fargo.

Files with other separators or lines above the column names are not supported.

## Nothing is dropped or added silently

Every rejected line must be skipped by name. Every possible duplicate and every row that
spans several lines must be kept or skipped. Confirming checks this again while it holds
the ledger lock, so a row that became a duplicate after the preview is refused with 409.

A row is a possible duplicate when the account already has a transaction with its date and
amount, even with another merchant name, or when an earlier line of the file has the same
date, amount and merchant. One stored transaction flags one row only. With one coffee
stored and two in the file, the second is reported as repeating a line of the file, which is
usually a real purchase. Transactions that differ by a day are not flagged.

## Repeats and undo

The preview's ID becomes the batch ID, and each row's `source_id` is that ID with its line
number. Confirming again returns the same batch, or 409 if the skipped lines differ or the
batch was undone.

Undo sets `removed_at` on the rows of one batch, as 0009 does for withdrawn rows. It deletes
the owner's categories, transfer answers and [choices to leave them
out](0019-leaving-transactions-out.md), because the rows never return and an
answer without its row would be reported as unapplied forever. An undone batch stays in the
list. To bring the rows back, import the file again.

## How long the uploaded file is kept

| Event | The raw file |
| --- | --- |
| Confirmed or cancelled | Deleted in the same step |
| Another preview for the same account | Replaced |
| 24 hours pass | Unusable at once. Deleted by the owner's next preview or by the bank worker, whichever comes first |

The worker's five-minute run ([0018](0018-bank-events-and-jobs.md)) deletes expired files,
so a file is gone soon after 24 hours even if its owner never returns. It calls
`finance_sync.expire_imports`, which runs with the administrator's rights and deletes nothing
else. The worker's own login can read no file. `make db-worker` creates the function, so
there is no migration.

**While the worker is off or not set up,** run `make db-expire-imports` once a day if there
are real users. It needs an administrator that can see every owner and fails for any
other login. The nightly copy leaves these files out ([0024](0024-backups.md)).

We considered keeping no file and sending it again to confirm. Then the server could not
tell whether the confirmed file is the one that was previewed.

## Access

`import_previews` and `imports` force row-level security, and their foreign keys include the
owner. A transaction's key to its batch also includes the account.

The private login could not write transactions before. It can now add rows and change
whether they count, but only rows that belong to an import: two policies refuse every
other row, and it cannot change an amount, date or merchant. The database would also let it
add a row to a batch that is already confirmed, or clear `undone_at`. Only the API prevents
those, within the owner's own imports. The demo login has no access
to either table.

## Rollout and rollback

Apply 0006 before deploying this code where people sign in. Private requests return 503 until
its tables exist. The demo endpoints do not use it, so a demo database can stay at 0005.

An administrator must run this for a private login provisioned before 0006, and again after a
downgrade and upgrade:

```sql
GRANT SELECT ON public.import_previews, public.imports TO finance_private;
GRANT DELETE, INSERT (owner_id, id, account_id, file_name, content, mapping)
    ON public.import_previews TO finance_private;
GRANT INSERT (owner_id, id, account_id, file_name, skipped_lines),
    UPDATE (undone_at) ON public.imports TO finance_private;
CREATE POLICY private_adds_imports ON public.transactions AS RESTRICTIVE
    FOR INSERT TO finance_private WITH CHECK (import_id IS NOT NULL);
CREATE POLICY private_hides_imports ON public.transactions AS RESTRICTIVE
    FOR UPDATE TO finance_private USING (import_id IS NOT NULL);
GRANT INSERT (owner_id, id, account_id, source_id, currency, amount, posted_on,
    pending, merchant, import_id), UPDATE (removed_at, current)
    ON public.transactions TO finance_private;
```

RKI-116 needs no migration. A waiting file keeps the names of its columns, and one with a
single amount column is stored as before, so either version of the code can confirm it. Code
from before RKI-116 can't confirm a waiting file with two amount columns: it answers 500 and
adds nothing, and the owner cancels and uploads again. Deploy the API before the website,
because an older API refuses the two new fields with 422.

To roll back, stop writes, run `make db-rollback` at 0006, then revert the change and run
`make setup`. The downgrade stops without changes while any batch is stored, because its
rows could never be undone again. Remove the batches and their transactions first. It deletes
files waiting for confirmation and takes back the private login's access to write
transactions.
