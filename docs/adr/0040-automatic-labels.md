# 0040 · Labels for what arrives without a category

Proposed for [RKI-191](https://linear.app/rkive15/issue/RKI-191). Zelle payments, cash
redemptions, cash, checks and loan payments arrive without a category, because
[0013](0013-plaid-mapping.md) names none that could be wrong. The owner had to sort them by
hand. On 2026-12-27 they asked for labels without any step of theirs, and to be able to change
a wrong one.

## Which category counts

A label comes last. The first of these that exists is in effect:

1. the owner's category for this one transaction
2. [their rules](0037-keyword-rules.md)
3. the category from the bank
4. our label

The first two can be a category that [the owner added](0039-own-categories.md). So changing a
wrong label works as for any other category, and a rule made from one transaction covers the
rest of that payee. We do not learn from single choices on our own: past transactions change
only after the owner agrees, as they decided for [0030](0030-category-rules.md).

## The labels

| Label | Given to | Counts as |
| --- | --- | --- |
| Sent to people | Money out whose description names Zelle, Venmo, Cash App or Apple Cash | Spending |
| Received from people | Money in that names one of them | Neither. It is listed apart from income |
| Cash and checks | Money out for a withdrawal of cash, or a check with a number | Spending |
| Loan payments | Money out that Plaid files under loans other than cards | Spending |
| Income | Money in that names a cash redemption, cash back or rewards | Income. It does not lower spending |

The description decides first. Where it says nothing, Plaid's
[detailed category](0028-provider-details.md) does for cash and loans, unless Plaid itself
calls its confidence low or unknown. The rules are
[fixed and tested](../../packages/financial-core/src/financial_core/automatic_labels.py).
There is no AI, and an amount only says in which direction money went.

Everything else stays uncategorized: deposits of cash and checks, wires, crypto, loan money
received, money that is returned, and payment apps such as PayPal that are often shops. Money
out among them still counts as spending.

## What a label does to the totals

This is the money rule, which the owner chose on 2026-12-27.

- **Money out counts as before.** It was spending without a name, and now it has one.
- **Money received from people never counts as income**, and does not lower spending either. A
  friend who pays back a dinner would look like salary. It no longer makes a month “partial”
  or asks for a category, because nothing about it is open. The owner can give one of them
  another category, such as Income for rent that someone pays them.
- **A redemption or reward becomes income.** Before, it was left out until it had a category.
- **A label is no answer about a transfer.** The matching of
  [0007](0007-cash-flow-and-transfers.md) does not see labels at all. Two transactions that
  could be a move between the owner's own accounts, such as a Zelle to themselves, wait as
  before and count as nothing until the owner answers. If the other account is not linked,
  nothing shows that it was a move, so it counts as spending, also as before.

A [test](../../tests/finance/test_cash_flow.py) goes through every mix of categories in a small
ledger and finds the same transfers and the same spending with labels as without.

## Storage

Nothing is stored. A label is worked out when the ledger is read, like the result of a rule. So
past transactions have theirs at once, a better rule needs no update of old rows, and going
back leaves nothing behind. We considered saving it when a transaction arrives. Then every
sync, import and correction would have to repeat it.

The owner can choose the four new categories by hand too. Migration 0025 lets
`category_overrides` and `category_rules` hold them. `transactions.provider_category` still
cannot, because no source reports them. The [export](0022-export-and-deletion.md) has what the
owner chose, and the file of transactions has the category in effect.

The demo has no labels, because its database can be older than the columns they need, and all
its transactions have a category.

## API

`automatic_category` in a transaction is our label, or null where the bank gave a category. It
stays there when the owner's choice wins. Money received from people has the exclusion
`not_counted_category`, as an own category that does not count.

## Rollout

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0025, after 0024 and its grants. It changes two checks and no row, and needs no new grants.
3. Deploy the worker, then the API, then the website. Until then the older website shows them
   as uncategorized in the list, and as “Unknown category” in the totals.

Totals can change on that day: redemptions and rewards become income, also in past months.

## Rollback

Older code cannot read the four new categories where an owner chose them, and the ledger of
that owner would fail to load. So `make db-rollback` at 0025 stops without changes while any is
stored. Before going back, give those rows another category, such as `other` for the three that
are spending and `transfer` for the other one:

```sql
UPDATE category_overrides SET category = CASE category
    WHEN 'received_from_people' THEN 'transfer' ELSE 'other' END
    WHERE category IN ('sent_to_people', 'received_from_people', 'cash_and_checks',
        'loan_payments');
UPDATE category_rules SET category = CASE category
    WHEN 'received_from_people' THEN 'transfer' ELSE 'other' END
    WHERE category IN ('sent_to_people', 'received_from_people', 'cash_and_checks',
        'loan_payments');
```

Then deploy the older website, API and worker. Labels that nobody chose need nothing.
