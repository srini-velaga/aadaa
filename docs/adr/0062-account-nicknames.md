# Account nicknames

An optional nickname belongs to the account under its existing owner and row security.
Bank updates and manual renames still use the original fields. The private API displays
the nickname, then the current nonblank bank name, then the stored account name. The
account editor receives the original name separately. Search and transaction downloads
use the displayed label. Matching, balances and transaction history do not use nicknames.

A changed label records the same account rename event as a manual rename, with no text.
The accounts file in a personal export includes the nickname. Clearing it stores null.
Deleting the account removes it with the row.

## Rollout

Before enabling collection the owner approves the privacy text and emails account holders.
Apply migration 0037. Existing private logins also need this grant.

```sql
GRANT UPDATE (nickname) ON public.accounts TO finance_private;
```

Deploy the private API before relying on editing. The website hides editing with an
older API and in the demo. No worker or demo grants change.

## Rollback

Return to the previous web and API versions. Leave the column in place to keep nicknames.
Downgrading 0037 refuses to drop a populated column.
