# 0037 · Always using a category for a keyword

Proposed for [RKI-186](https://linear.app/rkive15/issue/RKI-186). It widens
[0030](0030-category-rules.md). A rule there is for exactly one merchant name and stays within
spending, so it misses descriptions that differ each time, such as payments through an app, and
cannot say that something is income or a transfer. Now the owner starts from one transaction,
picks a category and a keyword, and uses it for that one, for new ones, or for past and new
ones.

## Which category counts

The first of these that exists:

1. the owner's category for this one transaction
2. an older rule for exactly this merchant name
3. the rule with the longest keyword that the description contains, and of two that are as
   long, the first in the alphabet
4. the category from the bank
5. [our own label](0040-automatic-labels.md)

A keyword is plain text. Letter case and extra spaces make no difference, and no sign has a
special meaning. There are no patterns, amounts or guesses. Rules for one merchant name are no
longer made, because a keyword can be the whole name. Those that exist keep working, and
Settings can change or remove them.

## What a rule does to income and spending

This is the money rule. A rule can set any of the 14 categories:

| Category | What happens to the transactions of the rule |
| --- | --- |
| Income | Money in counts as income. It does not lower spending, so cash back is income |
| Transfer, card payment | They count as neither income nor spending |
| Any other | Money out counts as spending, and money in lowers it |

**A rule never changes what the bank calls income, a transfer or a card payment.** A keyword
can match more than the owner thinks of, and one of those could come back into spending
although its purchases are counted already. The owner can still change such a transaction on
its own, or say that [a card isn't linked](0042-unlinked-cards.md).

**Without a rule nothing changes.** What the bank leaves uncategorized can show
[our own label](0040-automatic-labels.md), and every rule wins over that.

## Transfers

A rule for income or spending says nothing about pairs, as before. One for transfers or card
payments does, because leaving out only one side of a move would count its other side alone.
Money that was income when it was earned would be income again when it reaches the savings
account. So the matching of [0007](0007-cash-flow-and-transfers.md) runs in this order:

1. It matches by the owner's own categories and the bank's, as if there were no rules.
2. It matches what is left by the rules as well, but only two transactions that have no other
   possible partner at all, not even an uncategorized one.
3. What could still be a pair waits for the owner, now with the rules' transfers too.

So a rule never undoes a match, and never makes another transaction count that did not count
before. A [test](../../tests/finance/test_cash_flow.py) goes through every combination of
categories in a small ledger. An uncategorized payment can start to wait for an answer because
of a rule. It then leaves spending until the owner answers, as when a single transaction is
set to transfer.

We considered that the matching keeps ignoring rules. Then the case above would count twice,
and the owner would be asked about every payment that a rule has already explained.

## Before anything changes

While the owner types, the matching transactions are listed, and how many would get another
category. As in 0030, saving names that number, and if it is another one by then, nothing is
saved and the API answers 409. The transaction that the owner started from is part of it.

A keyword that matches different people or merchants says so. It compares the words of the
descriptions, without numbers and without “to” and “from”. This is a hint and never stops a
save: two branches of a shop can look like two merchants, and two people with the same name
look like one.

The suggested keyword is the first part of the description without numbers, because references
and dates differ each time.

The transaction that the owner started from always gets the category. Where the rule cannot
give it, it is saved as the owner's choice for that one: if the rule is only for new ones, if a
longer keyword comes first, or if the transaction had a choice of its own. That choice stays
when the rule is changed or removed.

“New” means the same as in 0030. A keyword has at most one rule. Saving another category for it
also changes the transactions of the older one, so there “new ones” alone is not offered.
Removing a rule gives its transactions back to the next rule, or to the bank's category.

## Storage

Nothing is copied into the transactions, as in 0030. The API now compares descriptions with
rules in its own code instead of in SQL, so that the preview, the list in Settings and the
totals use the [same function](../../packages/financial-core/src/financial_core/category_rules.py).
With 20,000 transactions and 100 rules, reading the ledger took 0.5 instead of 0.3 seconds on a
development machine.

| Column in `category_rules` | Content |
| --- | --- |
| `keyword` | As the owner wrote it. Null in a rule for a merchant |
| `keyword_key` | The same in small letters with single spaces, derived by the database |
| `merchant`, `merchant_key` | Null in a rule for a keyword |

The database keeps rules for a merchant within spending. Older code fails on any other category
there, and does not see keywords at all.

The rules are in the [export](0022-export-and-deletion.md), are erased with the owner and are
private to them. The demo has none and does not read this table, so its database can stay at an
older revision.

## API

| Request | Answer |
| --- | --- |
| `POST /v1/transactions/{id}/category-rule/preview` | What a rule would do. Without a keyword it suggests one. It saves nothing, and is a POST because a keyword must not be in an address |
| `PUT /v1/transactions/{id}/category-rule` | Saves `category` for `keyword` with `agreed_changes`. Null is for new ones only |
| `GET`, `PUT` and `DELETE /v1/category-rules` | As in 0030, now with the keyword |

A transaction has `rule_keyword` next to `rule_category`, so that its details can say which rule
it was.

## Rollout

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0023. It changes only the small table of rules. Then run this for a website login
   created before it, and again after a downgrade and upgrade:

```sql
GRANT INSERT (keyword) ON public.category_rules TO finance_private;
```

3. Deploy the worker, then the API, then the website. The older website cannot make rules with
   the new API and says so. Everything else in it works. The new API does not work without
   0023, except for the demo.

The worker's login needs nothing new.

## Rollback

Deploy the older website, API and worker. They ignore keywords, so those transactions show the
bank's category until the newer code is back. The list of rules in Settings cannot be loaded
while a keyword is stored. `make db-rollback` at 0023 stops without changes while any keyword is
stored, because it exists nowhere else.
