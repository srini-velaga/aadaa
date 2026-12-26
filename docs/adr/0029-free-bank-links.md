# 0029 · Three free bank links per person, in total

Proposed for [RKI-136](https://linear.app/rkive15/issue/RKI-136). Plaid charges for each
linked bank and month, also while the connection is broken, and sets no cap. So this limit
and the one on sign-ins without a link below, times the number of people, cap the cost. The owner chose three links in total,
which a disconnect does not give back, on 2026-12-25. Uploads and typed-in accounts never
touch Plaid and are free.

## What people read

It stands above the terms, before Plaid opens. The number comes from the API.

> You can link 3 banks in total, for free.
>
> All your accounts at one bank count as one if they share a sign-in. Disconnecting a bank
> does not free up a link. Repairing a connection does not use one.
>
> Uploads and accounts you type in are always free.

Accounts shows how many are used, also after every bank was disconnected. Once all are,
connecting a bank is off there, and the page points to a file or typing it in. The question
before a disconnect says that the link does not come back.

## What counts

A row in `provider_connections` is one used link. It is written once a bank is linked and
stays after a disconnect, so nothing else has to be stored.

| Uses a link | Does not |
| --- | --- |
| Every bank sign-in that was linked, however many accounts it has | A sign-in that was closed, failed or was refused as a duplicate |
| One that is broken, paused or disconnected | Repairing or resuming a bank |
| Linking a disconnected bank again | Sharing the investments of a linked bank |

**Sign-ins without a link** have their own limit, `UNUSED_SIGN_INS`, five in total. Plaid can
count a sign-in that it finished, although we remove it again at once. Such a sign-in ends
its consent (`withdrawn_at` without a connection), whatever stopped it, and can't be tried
again. Neither can one that was cut off, because nobody can say how far it came. A sign-in
that Plaid did not finish, for example in an outage, counts nothing.

An honest person rarely sees this. The page says which accounts were chosen, so a bank that is
linked already is noticed before Plaid finishes, and the key for the bank tokens is tried
before too. If Plaid, the bank or something of ours breaks right after Plaid finished, the
try is lost. The page then asks them to wait before the next one, and an extra link (below)
gives a try back.

One gap stays: if Plaid finishes a sign-in and its answer gets lost on the way to us, we don't
know it, so it isn't counted and can't be removed. Nobody can cause this on purpose.

Deleting the whole aadaa account deletes the count. Someone who is invited again starts at
zero.

## How it is enforced

- **Before Plaid opens,** `POST /v1/connections/link-token` answers 409 with `limit_reached`
  and stores no consent.
  It answers 409 without `limit_reached` when no sign-in without a link is left.
- **Before Plaid finishes a sign-in,** its consent is claimed under the owner's ledger lock,
  and the claim counts from then on. So sign-ins that run together can't pass the limit.
- **When the bank is stored,** the count is checked again under the owner's ledger lock. Of two
  sign-ins that finish together, one gets the last link. The other is removed at Plaid at once.
  Plaid may still count that one, as it does with a duplicate that is found late.

A sign-in that is over the limit of links is still exchanged first. Without the exchange nobody
could end its access at Plaid. One that comes when no sign-in without a link is left is not,
because each exchange may cost money. We never get a token for it, so nobody can read that
bank through it.

`GET /v1/connections/links` returns `used` and `limit`. The API is what enforces the limit.
The page only explains it.

## Changing the number

`FREE_BANK_LINKS` in `financial_core.connections` is the number for everyone. A lower one
disconnects nobody and only refuses new banks.

`owners.extra_bank_links` adds links for one person. It cannot take any away, so nobody gets
less than the number for everyone. No login of the apps can change it. Use it when a bank
broke for good through no fault of theirs, because connecting it again uses another link. Each
extra link also allows one more sign-in without a link. In
Supabase's SQL editor, with their email address in place of the example:

```sql
UPDATE public.owners SET extra_bank_links = extra_bank_links + 1
WHERE id = (SELECT i.owner_id FROM public.identities i
    JOIN auth.users u ON u.id = i.subject WHERE u.email = 'person@example.com')
RETURNING extra_bank_links;
```

It must show one row, with the new number of extra links. Running it again adds another one.
No row means that nobody with access has that address. If the key that locks the bank tokens is lost,
[the steps for that](../alerts.md#the-bank-token-key-cannot-be-used) give everyone's links back.

**The owner's own private site** starts with three like any other, and pretend banks that were
linked there count too. Plaid's Trial allows ten connections, so when real banks are turned on,
set theirs to ten on top of the pretend ones. This one can be repeated until the first real
bank is linked:

```sql
UPDATE public.owners o SET extra_bank_links = 7 +
    (SELECT count(*) FROM public.provider_connections c WHERE c.owner_id = o.id)
WHERE id = (SELECT i.owner_id FROM public.identities i
    JOIN auth.users u ON u.id = i.subject WHERE u.email = 'person@example.com')
RETURNING extra_bank_links;
```

It must show one row, with 7 or more.

## Access

Create the logins after 0017, or run this for a private login created before it, and again
after a downgrade and upgrade:

```sql
GRANT SELECT (id, extra_bank_links) ON public.owners TO finance_private;
```

The other logins need nothing. As with every private table, the API stops serving if `owners`
loses its row security. The [export](0022-export-and-deletion.md) leaves the number out, because
it says nothing about the person's money.

## Rollout and rollback

Apply 0017 and run the statement above, then deploy the API, then the website. The older
API works with the new column. Without the column or the statement, the new API answers 503
when a bank is linked, and the rest works. The demo needs nothing.

To go back, deploy the older website first, then the older API, because the new page connects
no bank without the count. That ends the limit. `make db-rollback` at 0017 also forgets the
extra links that were given.
