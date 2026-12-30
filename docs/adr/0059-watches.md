# 0059 · Watching what you spend

For [RKI-228](https://linear.app/rkive15/issue/RKI-228). A person picks merchants and categories, and
Trends then shows what they spent on them each month, with a monthly target if they want one. The
code is `financial_core.watches`.

A watch only looks. **It changes no transaction and no total**, sends nothing, and is not on
Overview. Nothing is watched until someone asks for it.

## The rules

- **It counts what the breakdown counts** ([0007](0007-cash-flow-and-transfers.md)): posted spending
  in USD, without transfers and what was left out. Refunds lower it, so it can be below zero.
- **A merchant** counts with every spelling that the breakdown puts under one vendor, in any
  category. It is kept as one of its transactions wrote it. A payment to a card that isn't linked
  belongs to the card and never to a merchant, also when they have the same name.
- **A category** is one that counts as spending, also a person's own.
- **A transaction counts once in a watch**, also if its merchant and its category are both in it.
- **Two watches can count the same transaction.** They are never added up.
- **The month before** is compared by the same days while a month has not ended, as in the
  breakdown.
- **Unknown is not zero.** There is no amount if nothing is known about the month or nothing is left
  in the watch, and no comparison without a month to compare with.
- **Left** is the target minus the amount, and negative when over it. It is about the whole month,
  and nothing is carried over to the next.

A renamed merchant is another vendor if the breakdown takes it for one. The person adds it to the
watch, and nothing guesses.

If a person removes one of their own categories, or it no longer counts as spending, it leaves every
watch. A watch can then be empty, and stays until they fill or remove it.

## What is stored

| Table | Content |
| --- | --- |
| `watches` | The owner, a random ID, the name, and the target if there is one |
| `watch_members` | The owner, a random ID, the watch, and one merchant, category or own category |

Both are limited to their owner by row security and foreign keys, are in the
[export](0022-export-and-deletion.md) and are erased with the owner. The
[log](0031-activity-log.md) has the random ID, and never a name, merchant or amount. The amounts are
worked out each time and not stored.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/watches?period=2026-12` | Every watch with its amount, the month before and what is left. Without a month it is the latest one |
| `POST /v1/watches` | Adds one with `request_id`, `name`, `target`, `merchants` and `categories`. Sending it again never adds a second one, and answers 409 if the first one has changed since |
| `PUT /v1/watches/{id}` | Replaces all but its ID. It repeats the `version` from the list, and answers 409 without saving if the watch changed since, such as on another device |
| `GET /v1/cash-flow/vendors` | Also has the `key` of each merchant, which a watch repeats in `merchant_keys`. So the page knows what is watched already, whatever store number the name has |
| `DELETE /v1/watches/{id}` | Stops watching |
| `GET /v1/transactions?watch={id}` | The transactions of a watch, with the other filters. The download takes it too |

The list also has pending transactions, which its [totals](0007-cash-flow-and-transfers.md) leave
out. So the spending of a whole month there is the amount of the watch.

A person can have 50 watches with 30 merchants and categories each. The demo has none, because
nothing can be saved there.

## Rollout

0. The privacy policy names what someone watches. Everyone with an account gets an email before this
   starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0036. It adds two empty tables. Then run this for a website login created before it, and
   again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT, DELETE, UPDATE (name, target) ON public.watches TO finance_private;
GRANT SELECT, INSERT, DELETE ON public.watch_members TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE ON public.watches, public.watch_members TO finance_worker;
CREATE POLICY worker_erases ON public.watches AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = watches.owner_id
    ));
CREATE POLICY worker_erases ON public.watch_members AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = watch_members.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new API does not work without 0036, except
   for the demo.

## Rollback

Deploy the older website, API and worker. The tables can stay, and the older worker can still
delete accounts. `make db-rollback` at 0036 stops without changes while anything is watched, because
that exists nowhere else.
