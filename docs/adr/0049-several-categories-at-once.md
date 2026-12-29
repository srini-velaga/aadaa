# 0049 · One category for several chosen transactions

Proposed for [RKI-225](https://linear.app/rkive15/issue/RKI-225). A keyword rule
([0037](0037-keyword-rules.md)) changes everything that matches it, also later. Someone who sees
three wrong rows wants to correct those three. They tick the rows, pick a category, see what
would change and save.

## What can change

The save is the owner's own category for each chosen transaction, as if they had opened each
one. No rule is made, so no other transaction changes, now or later. No money rule changes.

`POST /v1/transactions/categories/preview` gives each chosen transaction one outcome:

| Outcome | Meaning |
| --- | --- |
| `changes` | It would get the new category |
| `same` | It has that category already, whoever gave it, also when it is a transfer. The save leaves it alone |
| `transfer`, `card_payment` | It moves money between accounts, waits for that question, or pays a card. It is changed on its own, where the page explains what that does to the totals |
| `not_found` | A newer version replaced it. An ID of someone else looks the same |

Pending transactions and income can change.

## All or none

`PUT /v1/transactions/categories` names each transaction with the category that the owner saw.
Under the lock of the ledger it checks all of them again. If one has another category by now,
can't change anymore or is gone, the answer is 409 and nothing is saved. The page then offers to
check again. One that has the new category already is fine, so a save whose answer was lost can be
sent again.

At most 100 at once, on the page and in the API. There is no “select all matches”: everything
that changes was ticked by hand. Ticks go away with every other filter or view.

## Changing one in the list

The category of a row opens a list of categories, and picking one saves it with the endpoint
that the details use. On phones, where the category has no column, its icon does this. Rows that
the table above excludes don't offer it. The merchant still opens the details.

## Undoing it

There is no undo button. Picking “Use original” on a row takes the owner's category away.
Without this version of the API the page can't change several at once, and what was saved stays
valid for an older one, because it is stored like any other choice.
