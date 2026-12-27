# 0028 · Details that are stored before anything shows them

Proposed for [RKI-138](https://linear.app/rkive15/issue/RKI-138). Plaid sends more than
aadaa shows. The owner chose on 2026-12-25 to store a short list of it now, because Plaid
keeps no past values of balances, limits and holdings. What is not stored on a day cannot be
fetched later.

## What is stored

| Column | Plaid's field | What for |
| --- | --- | --- |
| `transactions.authorized_on` | `authorized_date` | The day of a purchase, which is often earlier than the day it posts |
| `transactions.merchant_source_id` | `merchant_entity_id` | One ID per merchant, however the bank writes the name |
| `transactions.category_detail` | `personal_finance_category.detailed` | Finer categories |
| `transactions.category_confidence` | `personal_finance_category.confidence_level` | How sure Plaid is of the category |
| `balance_snapshots.credit_limit` | `balances.limit` | How much of a card's limit is used |
| `provider_connections.access_expires_at` | `item.consent_expiration_time` | A warning before the bank's permission runs out |
| `securities.type`, `securities.sector` | `type`, `sector` | Finer allocation |
| `holdings.cost_basis`, `holdings.cost_currency` | `cost_basis` | Gains |
| `holding_snapshots.margin_loan` | `balances.margin_loan_amount` | What is borrowed to invest |

Codes such as a category or a security's type are kept in Plaid's own words, without a list
of allowed values, so a new one cannot stop an update. `securities.kind` and the
transaction's category stay as they are, and they alone decide what counts where.

**Nothing uses these columns yet**, apart from the detailed category, which has since come to
name some rows ([0040](0040-automatic-labels.md)) and to tell where a transfer went
([0045](0045-looking-ahead.md)). No total, category, transfer or report date changes,
and no screen or answer of the API shows them. Only the owner's
[export](0022-export-and-deletion.md) has them. Saving them costs no extra request to
Plaid and no other product.

## Rules

- **Empty means unknown, never zero.** A value that Plaid leaves out, or that is not of the
  expected kind, is left empty, and the row is saved as usual.
- **A credit limit is not stored for checking and savings accounts.** Plaid uses the same
  field for an agreed overdraft there. A limit in another currency than the account's is
  unknown.
- **What was paid is for the whole position.** Rows of one security are added up like their
  values. If one part is missing or in another currency, all of it is unknown, because part
  of the price would look like a gain. It has its own currency, since the price beside it can
  be unknown.
- **A margin loan belongs to the holdings.** Plaid sends it only with those, not with the
  account's balance. So it needs the consent for investments, and is saved once per snapshot.
- **Details follow their row.** They move with a transaction, a balance or a holding when
  the owner changes an answer about a [possible copy](0021-linking-a-bank.md), and leave
  with it when it is deleted. One gap: if such a change brings back an earlier reading of a
  day's balance, that day's credit limit is empty, because only the last one is stored.
- **A pending transaction without a purchase date gets Plaid's `date`.** Plaid documents that
  as the day it happened. Once posted, `date` is another day, so there it stays empty.
- **A stored holdings snapshot still never changes.** One that was saved without details stays
  without them, and the same moment reported again is not an error. The next moment has them.
- **Old transactions stay empty** until Plaid sends them again, which it does when the whole
  history is fetched.

We do not store the place of a purchase, check and payment references, names of card holders
or Plaid's raw answers.

## The consent texts

Both texts now cover these details, and say that some are stored before aadaa shows them. The
new versions are `2026-12-25` and `2026-12-25-investments`. The texts and the older ones are
in [0021](0021-linking-a-bank.md) and [0025](0025-brokerage-holdings.md). A stored consent
keeps the version that its owner agreed to.

**The worker does not check the version.** It would store the details for a bank that was
linked under an older text, too. No such bank may exist: before this is deployed, every bank
is disconnected and later linked again under the new text. The move to the
[new token key](../bank-updates.md) asks for the same, so both go in one update. If a later
version asks for more after real banks are linked, their owners must agree to it first.

## Access

Create the logins after 0016, or run this for a private login created before it, and again
after a downgrade and upgrade:

```sql
GRANT SELECT (access_expires_at) ON public.provider_connections TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one
missing login undoes everything that is sent together:

```sql
GRANT UPDATE (access_expires_at) ON public.provider_connections TO finance_worker;
GRANT UPDATE (authorized_on, merchant_source_id, category_detail, category_confidence)
    ON public.transactions TO finance_worker;
GRANT UPDATE (credit_limit) ON public.balance_snapshots TO finance_worker;
GRANT UPDATE (type, sector) ON public.securities TO finance_worker;
```

The website's login needs the first one only for the export, which fails without it. The
worker still cannot change a stored holding. The receiver's and the demo's logins need
nothing.

## Rollout and rollback

1. Turn bank updates off, after every bank is disconnected.
2. Make a [backup](../backups.md), and wait until it has succeeded.
3. Apply 0016 and run the statements above. It adds empty columns, so existing rows keep
   every value. Nobody should make an export meanwhile, because the two can block each other
   and one of them then fails. Nothing is lost, and it can be repeated.
4. Deploy the worker, then the API, and turn bank updates on.

The private environment also
[moves to the new token key](../bank-updates.md#moving-from-the-older-key) in this update. Its
guide has all steps of both in one order.

The older code works with the new columns, so nothing is down between 3 and 4. The new code
does not work without them. The hosted demo can stay at an older revision, because no code
that it uses reads or writes them.

To go back, deploy the older code first. That is enough, and keeps what was stored. In the
private environment, that only works back to the first version with the new token key, because
[older ones do not start](../bank-updates.md#moving-from-the-older-key) without the older key.

The older worker does not know these columns, so a transaction that Plaid changes meanwhile
keeps its old details, and the credit limit of a past day can be older than its balance. If an
owner changes the answer about a possible copy meanwhile, the holdings that move lose what was
paid and the margin loan. After going forward again, clear every connection's `cursor`, so that the
next sync fetches the whole history and replaces them. The other details are replaced by the
next update.

`make db-rollback` at 0016 also deletes these details for good. Limits, margin loans and what
was paid on past days cannot be fetched again.
