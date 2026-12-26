# 0006 · Provider contracts and optional capabilities

Proposed for [RKI-34](https://linear.app/rkive15/issue/RKI-34), part of
[RKI-7](https://linear.app/rkive15/issue/RKI-7). The contracts live in
`providers.contracts`.

## Optional per institution

| Capability | Per institution | When it is missing |
| --- | --- | --- |
| Connection lifecycle | Required | The institution cannot be linked. |
| Accounts | Required | Nothing else has an account to belong to. |
| Balances | Optional | The accounts are listed and their values are unavailable. |
| Transactions | Optional | Cash flow leaves out the institution and says so. |
| Positions | Optional | Investments read as unsupported. Never zero, never empty. |

A connection declares its capabilities when it is linked. Every optional fetch
returns `Unsupported` for a capability that is missing, so the type checker
makes callers handle it. The fetch result wins if the two ever differ, for
example after consent changes.

Support can also vary by account within one institution. A position report
names each investment account once, either with a snapshot or as unsupported.
Investment activity is in the master plan but not in this ticket. Add it as a
further optional capability. CSV import is a batch import, so it does not
implement these live interfaces.

## Missing is not zero

- A null balance, price, quantity or value means the provider did not report it.
- `Money` holds a fixed list of currencies. An account in any other currency has
  `currency=None` and no amounts. Its transactions are listed as unreadable.
- A transaction that cannot be normalized is listed in `unreadable` with its
  account, so the checkpoint never hides a loss. Keep any stored version and
  report that account's transactions as incomplete until a later change makes the
  row readable or removes it. A page lists only the newest version of each
  transaction, so an unreadable update is never masked by an older readable one.
- A snapshot that leaves out any holding is marked incomplete, so a consumer
  does not close positions that are only missing.
- An account of `unknown` type could be an asset or a debt. Leave it out of
  totals until it is classified.

## Signs

Transaction amounts are positive when money comes in to the owner and negative
when it goes out, on every account type. A card purchase is negative and a
payment received by the card is positive. Plaid reports the
[opposite sign](https://plaid.com/docs/api/products/transactions/), so its
adapter must negate every amount. Balances keep the rule from
[0002](0002-money-and-ownership.md): money owed on a debt account is positive.

## Transaction sync

The caller stores the cursor and commits it together with the changes. Fetching
from the same cursor again is always safe. On `SyncRestartRequired`, drop every
page of the current sync and restart from the cursor held before its first page.
While a new connection's history is being prepared, an adapter raises
`ProviderUnavailable` and never returns an empty page. If the history is complete and holds
no transaction, the page is empty and has no cursor, so the next sync starts from none again.

On `CursorRejected`, sync the full history from no cursor. That result shows what
exists now and does not list what was removed in between. In one commit, replace
the connection's stored transactions and unreadable markers with it and drop
whatever did not return, including pending items. There are two exceptions:

- A posted item dated before the oldest posted item returned for its account, or
  in an account with none, stays. A provider may offer less history than is
  stored.
- A stored row that returns as unreadable stays next to its marker. Any other
  stored row that stays keeps its marker too.

Neither holds for a marker of an account that the ledger never held and that the provider no
longer lists ([0021](0021-linking-a-bank.md)). It goes unless its transaction returned. What
an account has from an earlier ID stays until the new history covers its day, as 0021 says.

A marker with no readable date is treated as pending. If it was really an old
posted row that was never readable, recovery drops the marker and the gap is no
longer reported.

User edits follow the transaction ID.

A posted transaction gets a new ID and names the pending one it replaces when
the provider knows it. Within a normal sync, drop the pending row when `removed`
lists it. Storage also hides it as soon as the posted row names it
([0009](0009-ledger-storage.md)). The removal can arrive on a
[different page of the same
sync](https://plaid.com/docs/transactions/transactions-data/), so commit after
the last page. A pending transaction can also be removed without ever posting.

Provider types stay separate from the ledger's own transaction type
([RKI-35](https://linear.app/rkive15/issue/RKI-35)). The sync worker maps one
to the other.

## Privacy

Adapters return only contract types. Errors have fixed wording and are raised
`from None`, because a chained SDK error would put its response in logs. Tokens
are wrapped in `Secret`, which hides them from reprs and serialized dataclasses.
Account masks hold at most four characters.

## Testing an adapter

Subclass `CapabilitySuite` from `tests/providers/capability_suite_test.py` and
supply a harness. The harness states what the test institution really holds: its
capabilities, accounts, balances and investment holdings, and the transactions it
names after each sync. Every field except IDs and observation times is compared.
An adapter therefore fails if it turns a missing value into zero, flips a sign,
mislabels a debt, loses a named row or keeps a removed one.

This holds only for cases the test data contains. Give each adapter a sync that
spans several pages, a missing balance and an amount that a float cannot hold
exactly.

The suite cannot make a live provider change data in the middle of a sync or have
an outage. Each adapter also needs its own tests, with recorded synthetic
responses, that those cases raise `SyncRestartRequired` and
`ProviderUnavailable`.

The mock runs offline and replays the same answers from any process. It keeps
disconnects, expired sign-ins and queued failures in memory only.

## Rollback

Nothing imports these modules yet. Revert the pull request. There is no data or
configuration to undo.
