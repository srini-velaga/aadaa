# 0013 · Plaid responses and the provider contracts

Proposed for [RKI-43](https://linear.app/rkive15/issue/RKI-43). `providers.plaid`
maps Plaid's responses to the contracts in [0006](0006-provider-contracts.md). The
caller supplies the transport. [0021](0021-linking-a-bank.md) adds the live one, API
keys and Link.

## Amounts

- Bodies are parsed with `Decimal`, so the transport must return them unparsed.
- Plaid's [transaction
  amounts](https://plaid.com/docs/api/products/transactions/#transactionssync)
  are positive when money goes out. `_inflow` negates them, and nothing else does.
- [Balances](https://plaid.com/docs/api/accounts/) need no change. Plaid also
  reports money owed on a card or loan as positive, and an overpaid card as
  negative.
- Balances come from `/accounts/get`, which is free and cached. They carry the
  time of the last update from [`/item/get`](https://plaid.com/docs/api/items/),
  not the request time. Until there is one, they are temporarily unavailable.

## Accounts

Payroll, `other` and unrecognized types are `unknown`, so they stay out of totals.
So is a line of credit filed under investments, because it could be a debt.

## Categories

Plaid's [categories](https://plaid.com/documents/pfc-taxonomy-all.csv) map to the
ledger's. These stay uncategorized, because naming them could hide spending or
invent income under [0007](0007-cash-flow-and-transfers.md):

- loan payments other than to a card, which may reach a linked loan account
- loan money received
- cash, checks, wires, crypto and payment apps
- transfers that Plaid calls "other", and rows that it could not categorize

An uncategorized outflow still counts as spending unless it waits for transfer
review, and an uncategorized inflow is reported as unclassified. On 2026-12-24
the owner confirmed this for loan payments, cash, checks and payment apps. Since
[0040](0040-automatic-labels.md) such rows get a label of our own where it is clear what they
are. It is no category from Plaid, and the mapping here stays as it is.

Plaid's own detailed category is stored next to ours, with the other details in
[0028](0028-provider-details.md).

## Linking

A first sign-in asks for transactions only, with the longest history Plaid allows,
because that cannot be raised later. Plaid then hides institutions that offer only
investments.

If linking fails after the token exchange, the adapter removes the new Item and
raises `LinkRejected`, so the owner signs in again. If the removal fails too, the
Item stays at Plaid with no stored token. The transport therefore retries brief
outages, and the Item's ID is logged so that a leftover can be found.

## Errors

Errors are recognized by Plaid's [error codes](https://plaid.com/docs/errors/),
never by message. An unlisted one becomes a plain `ProviderError`, which does not
end the connection. `INVALID_API_KEYS` and `INVALID_ACCESS_TOKEN` become
`KeysRejected`. The second can mean that the API keys belong to another Plaid
environment, so neither shows that access has ended, and the worker never deletes a
token because of them.

Plaid's documentation names no error for an expired or unknown cursor. The adapter
treats `INVALID_FIELD` on a request with a cursor as `CursorRejected`, because the
cursor is the only value in it that changes.

## Investments

See [0025](0025-brokerage-holdings.md) for holdings. Investment activity is not fetched.

## Confirmed in Sandbox

The documentation leaves these open. `make check-plaid-sandbox` confirmed them on
2026-12-24:

- a bad cursor answers `INVALID_FIELD`
- a removed Item answers `ITEM_NOT_FOUND`, as documented
- an Item whose accounts have no transaction, such as only a brokerage account or a mortgage,
  answers `HISTORICAL_UPDATE_COMPLETE` with an empty `next_cursor`, and keeps doing so. The
  documentation gives an empty cursor only for transactions that are not ready yet. Seen by
  hand on 2026-12-26 ([RKI-154](https://linear.app/rkive15/issue/RKI-154))
- a sync from a saved cursor fails once the sign-in has expired. Other
  fetches ask `/item/get` first. This one does not, because that endpoint allows
  [15 requests a minute per
  connection](https://plaid.com/docs/errors/rate-limit-exceeded/) and a long
  history takes many pages. The worker fetches balances before each sync, which asks
  first.

## Rollback

See [0021](0021-linking-a-bank.md#rollout-and-rollback).
