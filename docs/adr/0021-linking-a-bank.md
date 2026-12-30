# 0021 · Linking a bank

Proposed for [RKI-9](https://linear.app/rkive15/issue/RKI-9). An owner links a bank
through Plaid, and can repair the connection later without losing anything. This has
run in the private environment since 2026-12-25, first with Plaid's free Sandbox.
The screens are in the accounts sheet on Overview ([RKI-88](https://linear.app/rkive15/issue/RKI-88)).

```text
Page → API: agree to the terms          → consent stored, link token
Page → Plaid Link: sign in to the bank  → public token
Page → API: finish                      → token sealed, accounts added, first job queued
```

The code is in `finance_api.linking`, `database.linking` and `database.credentials`.
`providers.plaid_http` sends the requests.

## Endpoints

All need a full sign-in ([0004](0004-verified-sessions.md)).

| Request | Effect |
| --- | --- |
| `GET /v1/connections/links` | How many bank links are used, and how many there are ([0029](0029-free-bank-links.md)) |
| `GET /v1/connections/consent` | The terms to show |
| `POST /v1/connections/link-token` | Stores the consent and opens a new sign-in, if a bank link and a [sign-in](0029-free-bank-links.md) are left |
| `POST /v1/connections` | Exchanges the public token, once for each consent |
| `POST /v1/connections/{id}/link-token` | Opens the sign-in again, to repair a connection |
| `POST /v1/connections/{id}/resume` | Updates a repaired or paused connection again |
| `POST /v1/connections/{id}/possible-copies/{copy}` | Says whether an account is one that is already here |

**The page never gets the bank's token.** It gets a link token, which opens one sign-in,
and passes on a public token, which the API can exchange for 30 minutes. It must keep both
in memory only. Bank tokens are never logged or returned, and tests check that.

**The first sync cannot get lost.** The connection, its sealed token, its accounts and a
job with its outbox entry ([0018](0018-bank-events-and-jobs.md)) are stored in one
transaction. If that fails, the API looks whether the Item was stored after all, and
removes it at Plaid if not. If it cannot look or remove, it logs the Item's ID, because
nothing else leads back to it.

**A repeated request links once.** A request claims the consent before it asks Plaid.
Another one with the same consent gets a 409 until the first is done, and then the same
connection. A claim that is older than five minutes was cut off, for example because the API
was killed. Its consent is used up, and the page starts a new sign-in. No transaction is
open while Plaid answers, so slow banks do not block other owners.

**Resuming asks Plaid first.** It works only if the bank lets us in again, whatever the
page says. If the page is closed after a repair but before it calls resume, the connection
still asks for a sign-in, and Plaid sends no event for this. **Reconnect should therefore
call resume first,** and open Link only when that answers 409. A paused connection whose
sign-in has expired meanwhile turns into one that asks for a sign-in. Plaid's `LOGIN_REPAIRED`
event covers repairs made in another app.

## Consent

`bank_consents` stores who agreed, when, to which version, and for what. The current
version, `2026-12-25`, covers accounts, balances and transactions, and names the details of
[0028](0028-provider-details.md):

> aadaa uses Plaid to connect to your bank. You sign in with Plaid or your bank, and aadaa
> never sees your password.
>
> aadaa reads the names, types and last digits of the accounts you choose, their balances
> and credit limits, and up to two years of transactions, with the dates, merchant and
> category of each. It also reads when your bank's permission runs out, if it does.
>
> It stores all of this, including details that it does not show yet, such as your credit
> limits.
>
> It keeps reading new balances and transactions until you disconnect.
>
> aadaa can only read. It cannot move money or change anything at your bank.

The first version, `2026-12-24`, was used with pretend banks only:

> aadaa uses Plaid to connect to your bank. You sign in with Plaid or your bank, and aadaa
> never sees your password.
>
> aadaa reads the names, types and last digits of the accounts you choose, their balances,
> and up to two years of transactions.
>
> It keeps reading new balances and transactions until you disconnect.
>
> aadaa can only read. It cannot move money or change anything at your bank.

A change to this text needs a new version, and the old text stays here. A consent without
a connection means that the owner agreed but did not finish, or that the finished sign-in
could not be linked ([0029](0029-free-bank-links.md)). It cannot be used once the version
has changed.

**Before real users,** the text needs a legal review.
[0022](0022-export-and-deletion.md) covers how an owner disconnects.

## Which products are asked for

Only transactions. That includes accounts and cached balances, and it has to come first,
because Plaid cannot extend the history later.

Investments are asked for on demand, through an
[update of the same connection](https://plaid.com/docs/link/update-mode/) with the
owner's added consent. That includes Robinhood. [0025](0025-brokerage-holdings.md) has the
terms and endpoints. Loans could be added the same way. Asking for them at first would show owners a longer list
to agree to, and Plaid bills some products for every connection. The cost is that Plaid
hides institutions without transactions, so an owner who has only a brokerage account
cannot link it yet.

## The same bank twice

Linking a bank again would count its accounts twice. The API compares the institution and
the name and last digits of each account, as
[Plaid suggests](https://plaid.com/docs/link/duplicate-items/), and answers 409 with the
connection that exists. A name or number that is missing counts as equal.

It checks twice: what the page reports, before the exchange, and what Plaid reports,
after it. The owner can still go ahead with `link_duplicate`, for example for two accounts
that only look alike. A duplicate found late is removed at Plaid and its sign-in is used
up. The answer then says `start_again`, and the next request needs `link_duplicate` from
the start.

One gap is left: if the same sign-in is sent twice under two consents, one request fails,
and the other stores the bank just while the first removes it at Plaid, the stored
connection no longer works. The owner then disconnects it and links the bank again. That
uses another bank link, so we [give one back](0029-free-bank-links.md#changing-the-number).

## An account that gets a new ID

Plaid [gives an account a new ID](https://plaid.com/docs/api/accounts/) when it cannot tell
that it is the same one, for example after the bank renamed it. The next sync then finds an
unknown account and stops. Resuming the connection compares every new ID with the accounts
that Plaid no longer lists for this connection:

| Compared with one that is gone | What happens |
| --- | --- |
| Name, last digits, type and currency are known and equal, and no other account looks the same | It is the same account and goes on under the new ID |
| The type, the name or the last digits are equal | We cannot know, so the owner is asked |
| None of these, or the currency differs, or one is a debt and the other is not | It is another account and is added |

Plaid's most common reason for a new ID is a new name, so most changes lead to a question.
We chose that over matching by last digits alone, because some banks give all accounts of a
member the same digits, and two different accounts must never be merged. An owner who shares
another account of the same type instead of the first one is asked too.

One risk is left: if an owner stops sharing one account and in the same step shares another
with the same name, digits, type and currency, the second goes on as the first. Plaid gives
us nothing to tell this from a new ID, except at Chase, PNC and US Bank, where
`persistent_account_id` could. We left that out until real banks show how often it matters.

**The question.** Until the owner answers, the new account counts in no total and its
transactions are kept as gaps ([0016](0016-transaction-sync.md)). The old account keeps
counting with its last balance. The owner chose this on 2026-12-24 over counting both:
totals can miss money for a while, but never count it twice. `possible_copies` in
`GET /v1/connections` lists the questions, and the overview and the cash flow carry a
warning with that name, beside the one about transactions that could not be saved.

- **The same account:** it keeps its ID, name, history and the owner's answers, and goes on
  under the new ID.
- **Another account:** it is added and counts from then on. The old one stays.

An answer also asks for an update, which runs once the connection works. If only one of the
old accounts was left for another question, that one is settled too. A later resume drops a
question that Plaid's list has settled.

The same question is asked about an account that the owner may have typed in before. What
such an answer does is in [0034](0034-typed-in-accounts-at-a-bank.md).

**An account without a place that Plaid no longer lists**, because its question was dropped or
the ledger cannot hold it, leaves no warning behind. The next sync fetches everything and
closes its gaps.

**An answer can change.** After a wrong "another account" the same money counts twice, and
after a wrong "the same account" two histories are mixed. So an answered question stays, and
`answered_copies` in `GET /v1/connections` lists it with the accounts that it can still name.
A `PUT` stores the new answer. The worker carries it out in the next job, in one transaction
and without asking the bank, so it also works while the bank wants a new sign-in. Until then
every total follows the old answer, and `changing` is true.

- **To another account:** the new account gets everything that came under the new ID:
  transactions, balances and holdings. What the old account hid or replaced since the answer
  counts there again, except pending charges and what the bank lists in another account now.
  If both have an equal transaction, the owner's category or other choice goes back to the
  old account's.
- **To the same account:** the old account gets all of it, as if a sync had just fetched it,
  and the second account is deleted.
- **To a different one of the old accounts:** the first change, then the second.

Balance entries are otherwise only ever added ([0005](0005-manual-balance-entries.md)). Here
the worker copies the last reading of each day to the right account and deletes the original,
because a leftover would count in the wrong one. The database allows that, and moving a
transaction to another account, only between the accounts that such a change names and only
while it is open. The worker cannot ask for one itself.

Some things are not restored exactly. A posted transaction that the bank withdrew under its
old ID after the first answer counts again in the old account, because we cannot tell that
from one withdrawn for the new ID. And if the new history had covered a transaction that
could not be read, the old account no longer warns about it. If both accounts have holdings
of the same instant, the old account keeps its own, and after a change to another account the
new one has none until the next update. If both accounts had a balance on the day of the
answer, the old account's counts again, with the start of that day as its time.

If carrying it out fails, the job stays unfinished and the sweep tries it again, three times
in all. After that the next job for this bank tries it again. A bank that is not updated by
itself has none, so after an hour the page says that it is not done, and the owner can ask
for it again (`change_is_late`). A change that was asked for before a disconnect is still
carried out.

An answer is history once Plaid gives that account another ID, or once the bank is
disconnected. It also cannot name an old account that the bank has updated since, that went
on under another ID by itself, or that another answer names. A change that has become
impossible when the worker gets to it is dropped, and the old answer stays.

**The history.** Either way the next sync fetches everything again. For an account that goes
on, Plaid may send its history in parts and with new transaction IDs. Each time an account
goes on, its `link_number` goes up by one, and each transaction keeps the number under which
it was last listed. After every sync, a row with an older number is hidden if a posted row
with the current number has the same date or one up to 31 days before it. So history that has
not arrived yet, or that Plaid no longer offers, keeps counting, and history that has arrived
counts once. The 31 days are our choice: a longer time could hide months that nothing
replaces, and a shorter one could count a row twice if the bank changed its date.

**An old ID that comes back** makes updates fail until the connection is resumed, instead of
leaving the account frozen. Resuming then goes through the same comparison.

If access ends while a question is open, the question and its warning go, and the account
stays out of the totals like any other that was never added. The warning about transactions
that could not be saved stays, because they are still missing.

## The screens

They are in `apps/web/app/(shell)/accounts`, for signed-in owners only. `banks.ts` holds the
steps and `plaid-link.ts` opens Plaid's window.

**No return address.** Plaid's window opens over our page. A bank with its own page or app
opens it in a pop-up or a new tab, and Plaid
[does this on desktop and phones](https://plaid.com/docs/link/oauth/) with or without a
return address. Our page stays open and hears the result. A return address would load the
page again, and then the link token would have to be stored somewhere. So we set none, and
`redirect_uri` needs no setting. The cost: browsers inside other apps, such as a mail app,
often block pop-ups, and banks with their own page do not work there. Someone who comes
back without finishing is told to allow pop-ups or to use Safari or Chrome.

If a phone drops the page while the bank's app is open, the sign-in is lost and nothing is
linked. The owner starts again.

**The question about a possible copy** stands above the banks on Accounts, with the new
account beside each one it resembles. The owner picks an answer and confirms it in a second
step that says what a wrong answer does. It also names other new accounts that the same
answer settles. If the reply is lost, the page looks at the list of questions and never
sends the answer again by itself. An answer can still get through after the page stopped
waiting, so an open question is no proof that it was lost. The question then stays on screen
until the page can say what became of it. Accounts with the same name, last digits, type,
last balance and day can't be told apart here, so the page offers no choice between them.
Net worth, cash flow and Investments say that accounts are left out and link to the
question. Investments counts them itself from `GET /v1/connections`, because holdings have
no warnings of their own. It counts a copy if that is an investment account or resembles one.

**The last digits.** `mask` in `GET /v1/accounts` holds the last digits that Plaid gives, at
most four characters. Plaid sends no full number and we store none. Accounts and the
question show them, and an account without them says nothing about it. They tell two
accounts of one name apart, unless the bank gives both the same digits. Then the question
shows their types and last balances. The digits are in the owner's export, and go when the
owner is deleted.

**Changing an answer.** The bank's card lists each answer that can still change, with
**Change answer**. That opens the same question again, and the second step says what moves.
Until the worker has carried it out, the card says so and the page keeps looking. A new
account that was only added because its one candidate was taken gets its own **Change
answer** once that candidate is free again, and stays a separate account until then. While a
change is on its way, an open question whose candidates are all taken says that the account
is about to be added, and asks nothing.

**An unclear answer is asked again.** Our server waits ten seconds and a bank can take
longer, so the page repeats the same request for about a minute, then offers **Check
again**. The consent makes this safe. For five minutes, as long as a claim lasts, the page
also looks for the new connection by itself. A sign-in that began in one session is never
sent in another.

**Plaid's script runs on our page.** Plaid allows it only from its own address and has no
fixed version, so we cannot pin it. It could read whatever the page can, including the
session. It is therefore loaded only once an owner agrees to the terms, and never in the
demo. The [content security policy](0035-content-security-policy.md) allows only what
Plaid lists.

**Accounts of a disconnected bank can be archived** on the same page, because linking it
again would otherwise count them twice.

## Protecting the tokens

Tokens are sealed before they reach the database, with a key in Google Cloud KMS that
never leaves Google. The API and the worker send a token there to seal or open it. The
owner and connection IDs are part of the seal, so a token copied to another row does not
open. A copy of the database alone therefore opens nothing, and neither does a copy of
every setting.

The owner chose this on 2026-12-25, before any real bank, over the key in Secret Manager
that they had chosen the day before. It
[costs](https://cloud.google.com/kms/pricing) about USD 0.06 a month plus USD 0.03 for
10,000 uses. What it means:

- **Whoever controls the Google project can still open tokens** while they are signed in,
  because the owner of a project
  [can use its keys](https://docs.cloud.google.com/kms/docs/reference/permissions-and-roles).
  They cannot take the key with them. Google records each use only if
  [Data Access logs](https://docs.cloud.google.com/logging/docs/audit/configure-data-access)
  are on for Cloud KMS, which the [setup](../bank-updates.md) asks for.
- **There is no copy of the key.** If the key or its Google project is destroyed, every
  bank has to be linked again, and nothing here can end the old access. We then
  [give the bank links back](../alerts.md#the-bank-token-key-cannot-be-used). Google waits
  [30 days](https://docs.cloud.google.com/kms/docs/destroy-restore) before it destroys a
  version, and it can be restored until then.
- **Banks wait for Google.** Each request is tried twice within seconds. After that an
  update counts as failed and is planned again, and the site says that the bank service is
  unavailable. A new link whose token cannot be sealed ends its access at the bank. Unlike
  after a week without an answer from a bank, the worker never gives up while the key
  fails, because it would delete a token that opens again once the key is repaired. Both
  kinds of failure share one count, and those of the key stop at five. A bank that does
  not answer right after a long failure of the key therefore gets five more days instead
  of a week. The owner accepted this on 2026-12-25.
- Every sealed token is opened once before it is stored. One that does not open could
  never be used to end the access.

To change the key, add a version with `gcloud kms keys versions create --primary`. New
tokens use it, and older ones still open while their version is enabled. If a token leaks,
a new key does not help: replace the token at Plaid with `/item/access_token/invalidate`.

For development, `BANK_TOKEN_KEYS` holds a key as `NAME:KEY`, with 32 bytes in Base64. It
is used only without `BANK_TOKEN_KMS_KEY`. The hosted services had such a key until this
change. Tokens that it sealed do not open with the key at Google, so
[disconnect those banks first](../bank-updates.md#moving-from-the-older-key).

## Access

Both tables force row-level security. Run this for a private login created before 0011,
and again after a downgrade and upgrade:

```sql
GRANT SELECT (owner_id, id, provider, source_id, institution_id, institution_name,
    state, failures, next_attempt_at, last_success_at),
    INSERT (owner_id, id, provider, source_id, institution_id, institution_name),
    UPDATE (state, failures, next_attempt_at)
    ON public.provider_connections TO finance_private;
GRANT INSERT ON public.provider_accounts TO finance_private;
GRANT SELECT, INSERT (owner_id, connection_id, key_id, sealed)
    ON public.connection_credentials TO finance_private;
GRANT SELECT, INSERT (owner_id, id, provider, version, scopes),
    UPDATE (connection_id, claimed_at)
    ON public.bank_consents TO finance_private;
GRANT INSERT (owner_id, id, connection_id, cause) ON public.sync_jobs TO finance_private;
GRANT INSERT (owner_id, job_id, number) ON public.job_outbox TO finance_private;
```

And this for one created before 0014:

```sql
GRANT UPDATE (cursor) ON public.provider_connections TO finance_private;
GRANT UPDATE (account_id, retired, link_number, name, mask)
    ON public.provider_accounts TO finance_private;
GRANT SELECT, INSERT, DELETE, UPDATE (kind, currency, may_be)
    ON public.possible_copies TO finance_private;
```

And for the worker's login, the first statement for 0011 and the others for 0014:

```sql
GRANT SELECT ON public.connection_credentials TO finance_worker;
GRANT UPDATE (link_number) ON public.transactions TO finance_worker;
GRANT SELECT (owner_id), DELETE ON public.possible_copies TO finance_worker;
CREATE POLICY worker_erases ON public.possible_copies AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = possible_copies.owner_id));
```

The private login can read sealed tokens, because a repair needs them, but it cannot
change or delete one. It cannot read jobs or the sync cursor. It can set
the cursor, and does so only to clear it, so that the next sync fetches everything.

## Running it

| App | Start | Settings, besides its database login |
| --- | --- | --- |
| API | `finance_api:app` | `PLAID_*`, `BANK_TOKEN_KMS_KEY`. Without them linking answers 503 and all else works |
| Receiver | `finance_api.receiver:app` | `PLAID_*` |
| Worker | `finance_worker:app` | `PLAID_*`, `BANK_TOKEN_KMS_KEY`, `TASKS_QUEUE`, `TASKS_WORKER_URL`, `TASKS_INVOKER`. Without `TASKS_QUEUE` it only answers health checks |

`PLAID_*` means `PLAID_ENV`, `PLAID_CLIENT_ID`, `PLAID_SECRET` and, once there is a
public receiver, `PLAID_WEBHOOK_URL`. `PLAID_ENV` is `sandbox` or `production`. Real
banks need Plaid's approval, and in the private environment the owner decided on them in
[RKI-92](https://linear.app/rkive15/issue/RKI-92). With production, a token from the Sandbox
counts as ended, because Plaid would refuse it for good and its owner could never be deleted.

Tests use a stand-in for Plaid. `make check-plaid-sandbox` runs the same steps against the
real Sandbox. See the [development guide](../development.md#plaids-sandbox). On 2026-12-24
all of them passed there. Plaid gave the same Item when a public token was exchanged twice
in a row, a duplicate was removed again, and a bank with an expired sign-in asked for a
repair and could not resume without one.

## Not covered yet

- **Plaid's window in our tests.** They use a stand-in for it. The owner tried the real one
  by hand on 2026-12-26 with `make try-devices` and Sandbox banks. Before the
  [script policy](0035-content-security-policy.md): Safari on a Mac, Chrome, and the app on an
  Android phone, with one bank that shared only accounts without transactions. With the
  policy: Safari on a Mac, at a bank with a page of its own, and Safari on an iPhone. Every
  bank was updated, and its access was ended before the test user was deleted.
- **Linking again after access ended.** This makes new accounts, so the old history stays
  on the old ones. The warning about duplicates appears here as well, until the owner
  archives the old account.
- **An account that the owner stops sharing** stays, with a balance that becomes stale.
- **A wrong match without a question.** An owner can only change what they were asked.
- **Unreadable transactions of the old ID.** Once the new history covers them, we forget
  them. After a change to another account, the old one no longer says that they are missing.
- **Old and new ID in one list.** We expect Plaid to list only one. If a retired ID appears
  beside its successor, we take them for two accounts after all and add it. A transaction
  that arrives late under the old ID is not counted when the new history covers its day.
- **Equal charges after a new ID.** Nothing stored tells apart two charges with the same date,
  amount and merchant. If the owner left one of them out and their new versions arrive in
  separate syncs, a charge can count that should not, or the other way round. This needs a
  duplicate that the bank withdrew, or transaction IDs that change at another time than the
  account's. The owner can correct it on the transaction.
- **An account whose ID, type, name and number all change at once.** It is added as another
  account. The old one keeps its last balance, with the warning for old balances.
- **A new ID before the owner resumes.** The connection retries for about a week and only then
  asks the owner to act. Nothing counts twice meanwhile, but balances get old.
- **Gaps that close early.** If a waiting account gets yet another ID, its gaps close with the
  first sync, although the history under the last ID may still be on its way. As after a
  first link, nothing says so meanwhile. A sync that was fetching everything while the
  account was dropped can also bring its gaps back, until everything is fetched again.
- **Accounts opened later.** Resuming adds an account that the owner shared since, but the
  repair does not ask Plaid to show the choice of accounts again.
- **Webhooks in the Sandbox.** Whether Plaid signs a repeated event again
  ([0018](0018-bank-events-and-jobs.md)) is still unchecked. The public receiver in the
  private environment would show it.
- **A public token used twice at the same moment.** Twice in a row gives the same Item, but
  Plaid does not say what happens at the same moment. If that gives the same Item too, and
  Plaid fails for one of the two requests right after the exchange, that one ends the access
  for both.
- **An Item that nobody knows.** If the API is killed between the exchange and the save, or
  Plaid's answer to the exchange is lost, the Item stays at Plaid and nothing here can end its
  access. The owner sees that the sign-in expired and starts again. They can end the old
  access at [my.plaid.com](https://my.plaid.com).
- **Plaid's trial limits.** `TRIAL_CONNECTION_LIMIT` and similar errors answer 503 like an
  outage.
- **A pending charge that posts** can lose its link to the pending one, if Plaid sends two
  versions of it in one page and only the first names the pending one. We do not know
  whether Plaid does that.

## Rollout and rollback

Apply 0015 and create the logins again ([0022](0022-export-and-deletion.md)) before
deploying the code that changes answers. Rolling it back keeps every answer as it is then
and forgets that it could change. A change that the worker has not carried out is dropped.

Apply 0014 and run its statements before deploying the code that matches accounts. Rolling
it back forgets the open questions. Their accounts stay out of the totals, and the next
resume after an upgrade asks again.

Apply 0011 and run the statements above before deploying this code where people sign in.
Private requests return 503 until then. The demo does not use these tables, so the hosted
demo can stay at an older revision and needs no new deployment.

To roll back, remove the `PLAID_*` settings, which stops new links, and pause the
schedule. `make db-rollback` at 0011 stops while any token or consent is stored: a lost
token leaves access open that nobody here can close. End the access at Plaid first, then
delete those rows. Then revert the change and run `make setup`.
