# 0030 · Always using a category for a merchant

Proposed for [RKI-111](https://linear.app/rkive15/issue/RKI-111). A category could only be
changed one transaction at a time, and rows from a CSV arrive with none. Now the owner can
say "always use Dining for this merchant".

> [0037](0037-keyword-rules.md) replaces the first two sections and the API below: rules are now
> made for a keyword and can also set income, transfer and card payment. The rest still applies.

## The rule

The first of these that exists is the category in effect:

1. the owner's category for this one transaction
2. the owner's rule for the merchant
3. the category from the bank

**A rule stays within spending.** It can set any category except income, transfer and card
payment. It also leaves a transaction alone if the bank calls it one of those three. So a
rule never moves money into or out of spending against the bank, and never undoes a
matched transfer. One without any category, such as from a CSV, does start to follow the
rule: money out counts as spending under that name, and money in counts as a refund that
lowers it. All 14 categories can still be set on a single
transaction.

**The same merchant** is the same name, ignoring letter case and extra spaces. There are no
patterns, amounts or guesses. Plaid's merchant ID from [0028](0028-provider-details.md) is
not used, because rows from a CSV have none.

The matching of transfers does not look at rules at all, so a rule never makes, ends or hides
a pair. Money out that waits for review and had no category does start to count as spending,
until the owner accepts the pair.

## Past transactions

A rule can change past totals, so the owner decides each time. aadaa first says how many
existing transactions would get another category. The owner then changes them all, or keeps
them all and uses the rule for new ones only. A save names the number that the owner agreed
to. If it is another one by then, nothing is saved and the API answers 409.

"New" means that aadaa did not have the transaction when the rule was saved. An old
transaction in a file that is uploaded later is new. A pending charge that was there and
posts later is not. Neither is one that the bank renames, withdraws and returns, or lists
in another account.

A bank can give an account [another ID](0021-linking-a-bank.md) and list its whole history
again. It can also give the transactions other IDs later. An equal transaction from the
older history says since when we have it. One without an equal is as old as the first one
there from that day or a later one, because the bank may list the same charge under another
name or amount. We prefer that over changing a past month without asking, and accept these
limits:

- A transaction that really is new, but is dated on or before the last day we had under the
  old ID, does not follow a rule for new ones. That includes older months that the bank
  sends for the first time then.
- Of several equal ones, the first decides for all of them.
- A charge that the new ID lists on a later day than any we had, such as a pending one that
  posted meanwhile, is new. Nothing links the two.
- If transactions get other IDs later than their account, only an equal one is recognized
  once the old ones are gone, and none if the new ones come first.
- An owner who says that two accounts are the same, and later that they are not, can have
  transactions in the second one that no longer follow a rule for new ones.

Without another ID for the account, transactions that come back under other IDs are new, as
they are for the owner's other answers. Older months that a bank sends for the first time
are new too. So is everything from a bank that was disconnected and linked again as a new
account.

A merchant has at most one rule. Saving another category for it changes the transactions of
the older rule too, so there "new ones only" is not offered. Removing a rule also names the
number of transactions that go back, and changes nothing if it is another one by then.

## Storage

Nothing is copied into the transactions. The ledger looks the rule up when it is read, so
removing a rule restores exactly what was there before, and undoing an import leaves the
rules in place.

| Table or column | Content |
| --- | --- |
| `category_rules` | One row per merchant: the name as it was written, and the category. `only_after` is when a rule for new transactions was saved, and null for one that counts for all |
| `known_since` in `transactions` | When aadaa first had any version of the charge |
| `merchant_key` in `transactions` and `category_rules` | The name in small letters with single spaces. The database derives it, so both always agree |

A rule with `only_after` counts for the transactions that aadaa knows since a later time. All
versions of a charge share the earliest `known_since`, whichever of them counts. Both times
come from the database's clock, and every write takes the ledger lock first, so a sync cannot
add a transaction between the count and the save.

We considered saving the rule's category on each transaction. Then every sync, import and
correction would have to repeat it, and removing a rule would need a record of what was
there. We also considered the transaction's own date instead of `known_since`. Then an old
file uploaded later would get no categories, which is what rules are for. A list of the
transactions that a rule leaves alone was built first. It missed the ones that get the
merchant's name later, or were hidden when the rule was saved.

The rules are in the [export](0022-export-and-deletion.md) and are erased with the owner.
The demo has no rules. It does not read these tables, so its database can stay at an older
revision.

## API

| Request | Answer |
| --- | --- |
| `GET /v1/transactions/{id}/category-rule?category=` | The merchant, its rule and how many transactions would change |
| `PUT /v1/transactions/{id}/category-rule` | Saves `category` with `agreed_changes`. Null keeps the existing ones |
| `GET /v1/category-rules` | Every rule, and how many transactions it sets |
| `PUT /v1/category-rules/{id}` | Another category for those transactions and new ones |
| `DELETE /v1/category-rules/{id}?agreed_changes=` | Forgets the rule |

Merchant names are never in an address, because servers keep a record of those.

## Access

Create the logins after 0018, or run this for a website login created before it, and again
after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT (owner_id, id, merchant, category, only_after), DELETE,
    UPDATE (category, only_after) ON public.category_rules TO finance_private;
```

And for the worker's login, if there is one. Run it apart from the first, because one
missing login undoes everything that is sent together:

```sql
GRANT UPDATE (known_since) ON public.transactions TO finance_worker;
GRANT SELECT (owner_id), DELETE ON public.category_rules TO finance_worker;
CREATE POLICY worker_erases ON public.category_rules AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = category_rules.owner_id
    ));
```

The worker can delete a rule only for an owner who asked to be deleted. It cannot read or
change the category in one.

## Rollout and rollback

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0018 and run the statements above. It writes every transaction again to add the
   derived name and the time, and changes no other value. Requests wait for it.
3. Deploy the worker, then the API, then the website. The older code works with the new
   tables. The new code does not work without them, except for the demo.

To go back, deploy the older code. It ignores the rules, so their transactions show the
bank's category until the newer code is back. An older worker can still erase an owner,
because the rules go with them. It does not keep `known_since` for a charge that posts or
moves, so such a transaction can follow a rule for new ones afterwards. `make db-rollback` at
0018 stops without changes while any rule is stored, because the rules exist nowhere else.
