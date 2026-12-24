# 0013 · Plaid responses and the provider contracts

Proposed for [RKI-43](https://linear.app/rkive15/issue/RKI-43). `providers.plaid`
maps Plaid's responses to the contracts in [0006](0006-provider-contracts.md). It
runs offline: the caller supplies a transport, and only tests do so today. The
live transport, API keys and Link belong to
[RKI-9](https://linear.app/rkive15/issue/RKI-9).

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
review, and an uncategorized inflow is reported as unclassified. Nothing uses
these choices until RKI-9, so they are open to correction.

## Linking

A first sign-in asks for transactions only, with the longest history Plaid allows,
because that cannot be raised later. Plaid then hides institutions that offer only
investments.

If linking fails after the token exchange, the adapter removes the new Item and
raises `LinkRejected`, so the owner signs in again. If the removal fails too, the
Item stays at Plaid with no stored token. RKI-9 should have its transport retry
brief outages, and log the Item ID so that a leftover can be found.

## Errors

Errors are recognized by Plaid's [error codes](https://plaid.com/docs/errors/),
never by message. An unlisted one becomes a plain `ProviderError`, which does not
end the connection. `INVALID_ACCESS_TOKEN` is one of these, because it can mean
that the API keys belong to another Plaid environment.

Plaid's documentation names no error for an expired or unknown cursor. The adapter
treats `INVALID_FIELD` on a request with a cursor as `CursorRejected`, because the
cursor is the only value in it that changes.

## Investments

Positions are always `Unsupported`, even on a connection that includes them.

## To confirm in Sandbox

RKI-9 should check these, which the documentation leaves open:

- the error for a bad cursor
- that a removed Item answers `ITEM_NOT_FOUND`, as documented
- that a sync from a saved cursor fails once the sign-in has expired. Other
  fetches ask `/item/get` first. This one does not, because that endpoint allows
  [15 requests a minute per
  connection](https://plaid.com/docs/errors/rate-limit-exceeded/) and a long
  history takes many pages. Until this is confirmed, the sync worker should call
  `connection_status` once before each sync.

## Rollback

No service imports this module. Revert the pull request.
