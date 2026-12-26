# 0025 · Holdings from linked brokerages

Proposed for [RKI-89](https://linear.app/rkive15/issue/RKI-89). A refresh also fetches
what investment accounts hold, once the owner has agreed. It saves complete snapshots as
in [0010](0010-holdings-storage.md), and nothing adds them to an account's value. This
works with Plaid's Sandbox only.

## Agreeing to share investments

The first sign-in still asks for transactions only ([0021](0021-linking-a-bank.md)). An
owner adds investments to a bank that is already linked:

| Request | Effect |
| --- | --- |
| `GET /v1/connections/consent/investments` | The terms to show |
| `POST /v1/connections/{id}/investments/link-token` | Stores the consent and opens Link to approve it |
| `POST /v1/connections/{id}/investments` | After Link reports success. Ties the consent to the connection and queues an update |

The connection, its accounts and their history stay, so nothing counts twice. This is
Plaid's [update mode](https://plaid.com/docs/link/update-mode/) with
`additional_consented_products`. Robinhood always requires it, and answers
`ADDITIONAL_CONSENT_REQUIRED` without it.

The terms are a consent of their own, version `2026-12-25-investments`, next to the one
for the bank. The rules in 0021 apply: a change needs a new version, the old text stays
here, and the text needs a legal review before real users.

> aadaa reads what your investment accounts at this institution hold: the name, type,
> sector, quantity, price and value of each investment, what you paid for it, your cash
> there, and what you have borrowed there to invest.
>
> It stores all of this, including details that it does not show yet, such as what you paid.
>
> Plaid or the institution may ask you to approve this. Your accounts stay linked as they
> are.
>
> It keeps reading new holdings until you disconnect.
>
> aadaa can only read. It cannot trade, move money or change anything there.

The first version, `2026-12-24-investments`:

> aadaa reads what your investment accounts at this institution hold: the name, quantity,
> price and value of each investment, and your cash there.
>
> Plaid or the institution may ask you to approve this. Your accounts stay linked as they
> are.
>
> It keeps reading new holdings until you disconnect.
>
> aadaa can only read. It cannot trade, move money or change anything there.

**The worker never asks Plaid for holdings without this consent.** The first request adds
the Investments product to the connection, which Plaid
[bills monthly](https://plaid.com/docs/account/billing/) outside the Sandbox. Nothing
else may hold it back: on 2026-12-24 the Sandbox gave the holdings of two pretend banks that
nobody had approved, one of them its Robinhood. So the page must send the consent only after
Link reports success, because Plaid may answer even if the owner closed Link.

**The screens** ([RKI-94](https://linear.app/rkive15/issue/RKI-94)) reuse those of 0021.
A bank's card on Accounts offers to share investments when it holds an active investment
account and `holdings` is `not_shared` or `unsupported`. Right after such a bank is linked,
the page also asks about it once above the banks (RKI-184). Investments says for each account
what to expect of its holdings. If the page gets no clear answer after Link, it sends the
same consent again, which changes nothing.

## What one refresh does

Balances and transactions come first and are saved as before. Holdings follow, and each
account is saved by itself. **A failure there is recorded and never counts against the
connection**, because enough of those pause it. That includes an error that would
otherwise ask for a new sign-in: the balances just worked, and the next refresh notices a
real one.

| `holdings` in `GET /v1/connections` | Meaning |
| --- | --- |
| `not_shared` | The owner has not agreed, or has disconnected |
| `waiting` | Agreed, and not fetched yet |
| `updated` | Every account that shares holdings was saved |
| `failed` | At least one account was not saved, and keeps its earlier holdings if it had any |
| `unsupported` | The institution shares none, or the owner did not approve it there |

An account that had holdings and is missing from the answer also counts as failed, whatever
the reason. Agreeing again sets the state back to `waiting`.

After a failure the connection is refreshed again after 15 minutes, 1 hour, 4 hours and
then every 12 hours as usual. An extra attempt before the planned one, such as for an
event, is not counted, so a short outage with many events cannot use up the short waits.
`HOLDINGS: DEFAULT_UPDATE` events start a refresh too
([0018](0018-bank-events-and-jobs.md)).

The first request can take
[a minute or longer](https://plaid.com/docs/link/initializing-products/), so this one waits
up to 90 seconds. It is not repeated at once, to stay within the ten minutes that a run has.

If balances or transactions fail, the holdings wait for the next attempt with them.

## When a snapshot is complete

Earlier holdings are replaced only by a complete list. These count as failed and change
nothing:

- an answer that is cut off, or that names an account it does not describe
- a holding of a security that the answer does not describe. It could be cash, and saving it
  would replace the name that we know
- an account without holdings although it has a value, if it had holdings before. If it
  never had any, it is `unsupported`
- a holding without a quantity

An account worth zero with no holdings is a complete, empty list. That is how the last
position leaves.

Plaid's answer has no time, so the snapshot gets the time of the last update from
`/item/get`. The adapter reads that before and after, and asks again if it moved.

## From Plaid's rows to positions

- **IDs.** A security's ID is computed from the owner, the provider and Plaid's
  `security_id`. It is the same each time and in every account, and differs between owners.
- **Several rows of one security** in an account are added up.
- **The price is for one unit.** Some rows quote it otherwise, such as bonds per 100 of
  face value. If quantity times price differs from Plaid's value by a cent or more, the
  unit price is the value divided by the quantity, rounded to 12 places. Three units worth
  10 therefore come back as 9.999999999999, so **round amounts to the currency before you
  show them.** Without a value, only stocks, funds and cash keep their price, because
  nothing shows what any other price is for. A row with a value of 0 beside a real price
  contradicts itself, so that security has neither.
- **Cash** in the account's currency becomes the snapshot's cash. If no row reports cash, it
  is unknown and not zero. Cash in another currency is a position, and so is a money market
  fund, although Plaid files it under cash.
- **No price** gives `unpriced`, and another currency gives `unsupported`
  ([0008](0008-holdings-and-allocation.md)). Both stay listed. Neither is converted or
  counted in coverage. A currency that the ledger does not know, such as SEK or a coin, is
  dropped with its amounts, so that holding is `unpriced`.

## Access

0013 adds `holdings_state`, `holdings_failures` and `holdings_success_at` to
`provider_connections`. The worker may add securities and snapshots and rename a security,
but not change or delete a stored snapshot. [0028](0028-provider-details.md) adds what was paid,
a margin loan, and a security's type and sector. Deleting an owner works as in
[0022](0022-export-and-deletion.md), whose export includes the new columns.

Run this for a private login created before 0013, and again after a downgrade and upgrade:

```sql
GRANT SELECT (holdings_state, holdings_failures, holdings_success_at),
    UPDATE (holdings_state, holdings_failures)
    ON public.provider_connections TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one
missing login undoes everything that is sent together:

```sql
GRANT SELECT, UPDATE (holdings_state, holdings_failures, holdings_success_at)
    ON public.provider_connections TO finance_worker;
GRANT SELECT (scopes) ON public.bank_consents TO finance_worker;
GRANT SELECT, INSERT ON public.securities, public.holding_snapshots, public.holdings
    TO finance_worker;
GRANT UPDATE (name, symbol) ON public.securities TO finance_worker;
```

## Not covered yet

- **Robinhood's own approval.** The Sandbox does not ask for what the real one requires. The
  owner approved the investments of a Sandbox bank in Plaid's window in the private
  environment on 2026-12-26, and its holdings appeared on Investments. The rest passed against Plaid's
  Sandbox on 2026-12-24: `make check-plaid-sandbox` linked a pretend brokerage, and its
  positions and cash added up to the account's value.
- **Investment activity, tax lots and returns** are not fetched.
- **An account that waits for the owner's answer** ([0021](0021-linking-a-bank.md)) also
  leaves its connection `failed` if the old account had holdings.
- **A closed account** keeps its last holdings, and its connection stays `failed` until the
  bank is disconnected, because an account cannot be archived before that. Its other
  accounts are still saved.
- **Which bank a consent is for** is stored once the page finishes, not when the owner
  agrees. A page that mixes up two of the owner's banks would share the wrong one.
- **Stopping only the investments.** An owner can disconnect the whole bank.
- **A corporate action** can give a security a new ID at Plaid. It then appears as one
  security that left and another that came.
- **An account sold down to cash that Plaid does not list** has a value and no holdings, so
  it keeps its old holdings with their date.
- **Accounts that were not chosen** when the bank was linked are not offered again. Link
  has a setting for that, which could also drop accounts by mistake.
- **An institution that offers only investments** still cannot be linked.

## Rollout and rollback

Apply 0013 and run the statements above before deploying this code where people sign in or
a sync runs. The demo does not use the new columns and can stay at an older revision.

If a later release changes how prices are worked out, connections show `failed` until Plaid's
next update, because a stored instant cannot change its contents.

To roll back, revert the code first, so that the worker stops asking for holdings. Then run
`make db-rollback` at 0013, which forgets only how the last updates went. Holdings and
consents stay. A connection that Plaid already bills for investments stays billed until it
is removed at Plaid.
