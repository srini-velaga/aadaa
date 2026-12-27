# 0047 · About how much each card earned

For [RKI-202](https://linear.app/rkive15/issue/RKI-202), on top of the
[list of cards](0046-card-list.md). The owner says which card a credit card account is, because
Plaid doesn't. aadaa then estimates what it earned in this calendar year, beside its annual fee.
The code is `financial_core.estimated_rewards`. The screen is a line below each credit card on
Accounts ([design guide](../design.md#card-rewards)).

It is an estimate, not what the bank paid. **It is in no other total.** Cash back that was paid out
already counts as income.

## The rules

The owner of aadaa decided on 2026-12-27:

- A point or a mile counts as one cent, for now.
- Every rate is shown. One that we can't match, such as wholesale clubs, has no amount, and its
  purchases count at the card's normal rate.
- Rotating categories count as activated. Nobody is asked. An
  [alert](0043-alerts.md#new-categories-of-a-card) before each quarter reminds the owner to do it and
  to add them.
- Refunds lower what was earned. Payments, fees and cash advances earn nothing.
- A rate that the person added wins over the list, also if it is lower. Otherwise the highest rate
  that fits counts, up to its limit. The rest goes to the next one that fits.

Everything below is our own detail.

### Which purchases count

Those that count as spending ([0007](0007-cash-flow-and-transfers.md)), without fees, cash, loans
and money sent to people. So what someone leaves out of their totals, or marks as a transfer, earns
nothing here either. Money that arrives without a category may be a payment or a refund, and is
neither.

What kind of purchase it is comes from Plaid's detailed category, which we already store
([0028](0028-provider-details.md)). A card goes by the shop, so another category that the person
chose changes nothing. A row without a detailed category, such as an upload, goes by its category
if that is groceries, dining or travel. Otherwise it earns the normal rate. So do bars, parking,
tolls and superstores, which only some cards count.

### Rotating and chosen categories

The list doesn't say which categories these are. A person adds them with a rate, and with dates if
they like. An added rate that is as high as the card's rotating or chosen one gets the limit of
that one, and all of these share it. If the list changes the limit, each purchase goes by the one
of its day. Any other added rate has no limit.

### Limits and refunds

A limit starts again with each calendar month, quarter or year. It goes on when the list rewords a
rate or changes it during the year. Two rates that a card has at the same time never share one.

A refund first lowers what was above the limit, because that earned the least, and then makes room
below it. This also holds when the card's rates changed since the purchase: the refund takes back
what the purchase earned then. If purchases with today's rates and with earlier ones both fit, those
with today's come first. If we don't know the purchase, such as one of last year, or its limit has
started again, the refund counts at the highest rate that fits. So a card can be below zero.

Amounts are added up exactly and rounded to a cent for each rate. The total is the sum of what is
shown.

### What is missing

- **`since`** is the first day that the amounts include. It is after January 1 if we know no
  earlier transactions of the account.
- **Nothing is known** without transactions, for an account in another currency, or if no rate of
  the card can be used. The amount is then empty, never zero.
- **95 of the 441 cards had no normal rate in the list** on 2026-12-27. For those, only the matched
  purchases count, so the estimate is too low.

## Limits of this

- The list gives some cards the same limit for several rates, and doesn't always say that they
  share it. Each has its own here. For a few cards the estimate is too high once much was spent.
- A shop can be another kind of purchase to the bank than to Plaid.
- Welcome bonuses, credits, and rates for one shop or a bank's travel site are not in it.
- A typed-in account that turns out to be a bank's account ([0034](0034-typed-in-accounts-at-a-bank.md))
  is archived. The card has to be picked again for the bank's.

## What is stored

| Table | Content |
| --- | --- |
| `picked_cards` | The owner, the account, and the card's ID in the public list |
| `added_card_rates` | The owner, the account, a random ID, a rate, its categories, and the first and last day if there are any |

Nothing new comes from the bank. Both tables are limited to their owner by row security and foreign
keys, are in the [export](0022-export-and-deletion.md) and are erased with the owner. The
[log](0031-activity-log.md) has the account or the random ID, and never the card. The amounts are
worked out each time and not stored.

Picking another card keeps the added rates, because people correct a wrong pick. Taking the pick
back removes them.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/card-products` | Every card of the list. It is searched on the page, so what someone types is in no address and no log |
| `GET /v1/card-rewards` | Every open credit card account, with its card, the rates and what they earned |
| `PUT /v1/accounts/{id}/card` | Picks or changes the card with `card_id`, and returns its rewards |
| `DELETE /v1/accounts/{id}/card` | Takes the pick back, with the added rates |
| `POST /v1/accounts/{id}/card/rates` | Adds a rate with `request_id`, `rate`, `categories`, `starts_on` and `ends_on`, and returns the card's rewards |
| `DELETE /v1/accounts/{id}/card/rates/{rate_id}` | Removes an added rate |
| `GET /v1/demo/card-rewards` | The same answer as `GET /v1/card-rewards`, for the synthetic owner on the last day of the sample |

A person can add 200 rates.

The [demo's card](../../database/sample_card.py) and its bank are made up. It is part of the code
and stored nowhere, so the demo's database needs no card tables, and nobody can pick it for a real
account. Its rotating categories are filled in for the sample's last quarter, not for the next one.
The sample has no codes from a bank, so only groceries, dining and travel can earn a rate of their
own.

## Rollout

0. The privacy policy names the card that someone picks and what they add. Everyone with an account
   gets an email before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0030, after 0029 and the grants of [0046](0046-card-list.md#rollout). It adds two empty
   tables. Then run this for a website login created before it, and again after a downgrade and
   upgrade:

```sql
GRANT SELECT ON public.card_products, public.card_rates TO finance_private;
CREATE POLICY private_reads ON public.card_products FOR SELECT TO finance_private
    USING (true);
CREATE POLICY private_reads ON public.card_rates FOR SELECT TO finance_private
    USING (true);
GRANT SELECT, INSERT, DELETE, UPDATE (card_id) ON public.picked_cards TO finance_private;
GRANT SELECT, INSERT, DELETE ON public.added_card_rates TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE ON public.picked_cards, public.added_card_rates
    TO finance_worker;
CREATE POLICY worker_erases ON public.picked_cards AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = picked_cards.owner_id
    ));
CREATE POLICY worker_erases ON public.added_card_rates AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = added_card_rates.owner_id
    ));
```

3. Deploy the worker, then the API. The new API does not work without 0030, except for the demo.

## Rollback

Deploy the older website, API and worker. The tables can stay, and the older worker can still
delete accounts. `make db-rollback` at 0030 stops without changes while any card is picked, because
that exists nowhere else.
