# 0046 · A list of credit cards with their rates and fees

For [RKI-201](https://linear.app/rkive15/issue/RKI-201). It is the first part of card rewards: a
card on Accounts should say about how much it earned this year, beside its annual fee. For that,
aadaa has to know what each card earns. On 2026-12-27 the owner chose to depend on a public list
and not to check it against the banks' pages. What a card earned is in [0047](0047-card-rewards.md).

## The source

[OpenCard DB](https://github.com/thedavidweng/opencard-db) lists the credit cards of the US and
two other countries. We keep the 441 US cards, also those that banks no longer offer, because
people still hold them. The [data](https://github.com/thedavidweng/opencard-db/blob/main/LICENSE-DATA)
is under CC BY 4.0, so **the screen that shows it has to name the source and the license**. The
pictures belong to the banks, and we take none.

We fetch the newest release from the CDN that the list's guide recommends. GitHub's own address
for the newest release can't be used: the project also releases a tool there, and in December 2026
that one was the newest and had no cards in it.

The list is young and mostly one person's work. Some rates are missing or late, and we show them
as they are. People can add what is missing ([0047](0047-card-rewards.md)).

## The refresh

The worker's sweep ([0018](0018-bank-events-and-jobs.md)) asks for the list when it is due, after
all bank work. That needs no new schedule, of which only three are free.

| Case | What happens |
| --- | --- |
| A good list | It is stored in one transaction, and is due again in a week |
| The site can't be reached | The last list stays. We try again a day later. It is an error, which [sends an email](0027-failure-alerts.md), only once the last good list is two weeks old or there is none |
| The file is broken, or one card in it has a form that we don't know | The last list stays, we try again a day later, and it is an error at once |
| It has less than three quarters of the cards that were listed last time | The same |
| Two sweeps at the same time, or one that dies | Only one asks for it. The next try is a day later |

The three times and the three quarters are our own choice. A failure never fails the sweep, so
Google doesn't repeat it. The request goes to the CDN without anything about us or anyone who
uses aadaa.

## What a rate is

A row in `card_rates` holds the list's own words, its number and its limit. The rate of all other
purchases is a row without a label. **Every rate is kept**, whether we can use it or not.

- **A changed rate counts from the day we first saw it** (in UTC). It is a new row, and the old
  one ends on that day, so earlier purchases keep it. Other words or another limit are a changed
  rate too. The worker's login can end a row, but not change what it says.
- **The first rates of a card count from the beginning.** Otherwise nothing before the first load
  would earn anything. The list doesn't say since when a bank offers a rate.
- **A card that leaves the list stays** with its rates, marked as no longer listed.
- **The annual fee is only the current one.** Empty means unknown, never zero.

## What the words mean

`financial_core.card_rewards` works this out each time a rate is read, like the labels of
[0040](0040-automatic-labels.md). So better rules need no update of stored rows.

**Categories.** A label is split at commas and at “and”, and each part has to be a phrase that we
know, such as “restaurants” or “U.S. supermarkets”. Only kinds of purchases that Plaid's detailed
category can tell apart have a phrase. A flight, a hotel or a rental car is also travel, so for
those both can fit. A rate has no category at all when

- it says that it depends on where, when or how someone pays, such as “booked through”, “.com”,
  “with an eligible membership”, “only”, a date or a day of the week,
- it has brackets that are not an example, an exception, a limit or a list,
- it is for whatever someone buys most, or
- it has a limit that only its words give, or one that we can't read, because the estimate would
  then ignore the limit.

A shop or a brand is no known phrase, so it never matches. A rate with both, such as “Grocery
stores and wholesale clubs”, matches what we know. **An estimate from this is rather too low than
too high.** On 2026-12-27, 341 of the 675 bonus rates matched. Most others are for one brand or a
bank's own travel site.

**Limits** are per month, quarter or year. A billing cycle counts as a month and a card's own year
as the calendar's, because we don't know when they start. The list also gives the same limit to
several rates of one card, and does not always say that they share it.

**Rotating and chosen.** A rate for categories that the bank changes each quarter, or that the
person picks, is marked as such and has no categories. The list doesn't say which ones they are.

## Access

The tables name nobody, so there is nothing to export or delete. The worker keeps them, and since
[0047](0047-card-rewards.md) the website's login can read them.

## Rollout

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0029, after 0028. It adds three empty tables. Then run this for a worker login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, UPDATE (name, issuer, annual_fee, unit, listed)
    ON public.card_products TO finance_worker;
GRANT SELECT, INSERT, UPDATE (ended_on) ON public.card_rates TO finance_worker;
GRANT SELECT, INSERT, UPDATE ON public.card_list_refresh TO finance_worker;
CREATE POLICY worker_keeps ON public.card_products TO finance_worker
    USING (true) WITH CHECK (true);
CREATE POLICY worker_keeps ON public.card_rates TO finance_worker
    USING (true) WITH CHECK (true);
CREATE POLICY worker_keeps ON public.card_list_refresh TO finance_worker
    USING (true) WITH CHECK (true);
```

3. Deploy the worker. Its next sweep loads the list, and its log then says how many cards there
   are. Without 0029 it still updates banks, but writes an error with each sweep.

The API and the website need nothing. The hosted demo has no worker, so it never fetches the list.

## Rollback

Deploy the older worker. The tables can stay. `make db-rollback` at 0029 deletes them. The list
comes back with the next refresh, but not what a rate was before it changed.
