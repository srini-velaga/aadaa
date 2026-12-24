# 0021 · Linking a bank

Proposed for [RKI-9](https://linear.app/rkive15/issue/RKI-9). An owner links a bank
through Plaid, and can repair the connection later without losing anything. This works
with Plaid's free Sandbox only, and nothing here is deployed. The screens are on Accounts
([RKI-88](https://linear.app/rkive15/issue/RKI-88)).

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
| `GET /v1/connections/consent` | The terms to show |
| `POST /v1/connections/link-token` | Stores the consent and opens a new sign-in |
| `POST /v1/connections` | Exchanges the public token, once for each consent |
| `POST /v1/connections/{id}/link-token` | Opens the sign-in again, to repair a connection |
| `POST /v1/connections/{id}/resume` | Updates a repaired or paused connection again |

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
connection. A claim ends after five minutes, in case the API was killed. No transaction is
open while Plaid answers, so slow banks do not block other owners.

**Resuming asks Plaid first.** It works only if the bank lets us in again, whatever the
page says. If the page is closed after a repair but before it calls resume, the connection
still asks for a sign-in, and Plaid sends no event for this. **Reconnect should therefore
call resume first,** and open Link only when that answers 409. A paused connection whose
sign-in has expired meanwhile turns into one that asks for a sign-in. Plaid's `LOGIN_REPAIRED`
event covers repairs made in another app.

## Consent

`bank_consents` stores who agreed, when, to which version, and for what. The first
version, `2026-12-24`, covers accounts, balances and transactions:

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
a connection means that the owner agreed but did not finish. It cannot be used once the
version has changed.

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
connection no longer works. The owner then disconnects it and links the bank again.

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

**An unclear answer is asked again.** Our server waits ten seconds and a bank can take
longer, so the page repeats the same request for about a minute, then offers **Check
again**. The consent makes this safe. For five minutes, as long as a claim lasts, the page
also looks for the new connection by itself. A sign-in that began in one session is never
sent in another.

**Plaid's script runs on our page.** Plaid allows it only from its own address and has no
fixed version, so we cannot pin it. It could read whatever the page can, including the
session. It is therefore loaded only once an owner agrees to the terms, and never in the
demo. A content security policy, if we add one, must allow what
[Plaid lists](https://plaid.com/docs/link/web/#csp-directives).

**Accounts of a disconnected bank can be archived** on the same page, because linking it
again would otherwise count them twice.

## Protecting the tokens

Tokens are sealed with AES-256-GCM before they reach the database. The owner and
connection IDs are part of the seal, so a token copied to another row does not open. The
key is in `BANK_TOKEN_KEYS`, which only the API and the worker get. A copy of the
database alone therefore opens nothing.

The owner chose this on 2026-12-24 over a key held in Google Cloud KMS. It costs nothing,
but whoever can read the setting can copy the key. KMS never hands its key out and logs
each use, for about USD 0.06 a month plus USD 0.03 for 10,000 uses. Look at this again
before real banks. `key_id` on each row allows a gradual move.

**Keep a copy of the key in your password manager.** Without it, every bank has to be
linked again, and nothing here can end the old access.

To change the key, deploy the API and the worker twice: first with `old:…,new:…`, so that
both can open what the new key seals, then with `new:…,old:…`, so that it is used. Keep
the old key while any row names it. There is no command yet that seals stored tokens
again. If a key leaks, that is not enough either: replace the tokens at Plaid with
`/item/access_token/invalidate`.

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

And for the worker's login:

```sql
GRANT SELECT ON public.connection_credentials TO finance_worker;
```

The private login can read sealed tokens, because a repair needs them, but it cannot
change or delete one. It cannot read jobs or the sync cursor.

## Running it

| App | Start | Settings, besides its database login |
| --- | --- | --- |
| API | `finance_api:app` | `PLAID_*`, `BANK_TOKEN_KEYS`. Without them linking answers 503 and all else works |
| Receiver | `finance_api.receiver:app` | `PLAID_*` |
| Worker | `finance_worker:app` | `PLAID_*`, `BANK_TOKEN_KEYS`, `TASKS_QUEUE`, `TASKS_WORKER_URL`, `TASKS_INVOKER`. Without `TASKS_QUEUE` it only answers health checks |

`PLAID_*` means `PLAID_ENV`, `PLAID_CLIENT_ID`, `PLAID_SECRET` and, once there is a
public receiver, `PLAID_WEBHOOK_URL`. **`PLAID_ENV` accepts only `sandbox`.** Real banks
need Plaid's approval and the owner's decision, so allowing them takes a code change.

Tests use a stand-in for Plaid. `make check-plaid-sandbox` runs the same steps against the
real Sandbox. See the [development guide](../development.md#plaids-sandbox).

## Not covered yet

- **A run in Plaid's real window.** Tests use a stand-in for it. The real script was
  loaded once and opened its window with a made-up token, which it refused. Before real
  banks, link a Sandbox bank that has its own page on a computer, an iPhone and an Android
  phone, and also from the app on the home screen, where new tabs may behave differently.
- **Linking again after access ended.** This makes new accounts, so the old history stays
  on the old ones. The warning about duplicates appears here as well, until the owner
  archives the old account.
- **An account that the owner stops sharing** stays, with a balance that becomes stale.
- **An account that gets a new ID.** Plaid can
  [do this](https://plaid.com/docs/api/accounts/), for example when the bank renames the
  account. Resuming then adds it as a second account, and the old one keeps its last
  balance, so the money counts twice until the owner archives one. This needs a fix before
  real banks.
- **Accounts opened later.** Resuming adds an account that the owner shared since, but the
  repair does not ask Plaid to show the choice of accounts again.
- **Webhooks in the Sandbox.** Whether Plaid signs a repeated event again
  ([0018](0018-bank-events-and-jobs.md)) needs a public receiver to find out.
- **A public token used twice at the same moment.** Plaid does not say if that gives the
  same Item. If it does, and Plaid fails for one of the two requests right after the
  exchange, that one ends the access for both.
- **An Item that nobody knows.** If the API is killed between the exchange and the save, or
  Plaid's answer to the exchange is lost, the Item stays at Plaid and nothing here can end its
  access. The owner sees that the sign-in expired and starts again.
- **Plaid's trial limits.** `TRIAL_CONNECTION_LIMIT` and similar errors answer 503 like an
  outage.
- **A pending charge that posts** can lose its link to the pending one, if Plaid sends two
  versions of it in one page and only the first names the pending one. We do not know
  whether Plaid does that.

## Rollout and rollback

Apply 0011 and run the statements above before deploying this code where people sign in.
Private requests return 503 until then. The demo does not use these tables, so the hosted
demo can stay at an older revision and needs no new deployment.

To roll back, remove the `PLAID_*` settings, which stops new links, and pause the
schedule. `make db-rollback` at 0011 stops while any token or consent is stored: a lost
token leaves access open that nobody here can close. End the access at Plaid first, then
delete those rows. Then revert the change and run `make setup`.
