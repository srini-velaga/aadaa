# 0039 · Categories that people add

Proposed for [RKI-189](https://linear.app/rkive15/issue/RKI-189). The 14 categories are fixed in
the code. Now an owner can add their own with a name and how it counts: spending, income, or not
counted. It works everywhere the built-in ones do: for one transaction, in the
[rules](0037-keyword-rules.md), as a filter, on Overview and in the downloads.

## How it counts

An own category has no money rule of its own. Each counts exactly like a built-in one:

| The owner picks | It counts like | What happens |
| --- | --- | --- |
| Spending | Other | Money out counts as spending, and money in lowers it |
| Income | Income | Money in counts as income. It does not lower spending |
| Not counted | Transfer | Neither income nor spending |

So everything in [0007](0007-cash-flow-and-transfers.md) and 0037 applies unchanged. A rule never
moves what the bank calls income, a transfer or a card payment into an own category.

“Not counted” also takes part in the matching of transfers. If an owner marks one side of a move
as not counted, the other side can still find it. Otherwise the other side would count alone. We
considered keeping it out of the matching, and a move that arrives without a category would then
look like spending.

A transaction that is left out for its own category has the reason `not_counted_category`, not
“one-sided transfer”. The owner said that it does not count, so nothing is missing and the month
is not partial because of it.

## Names

A name has at most 40 characters. It is unique for its owner, ignoring letter case and extra
spaces, also against the built-in names and “Uncategorized”. An owner can add 100.

A built-in category that aadaa adds later can have the name of an own one. Both then stay.

## Changing and removing

A new name changes nothing else. Before how it counts changes, or before it is removed, the owner
sees how many transactions are in it. As in 0037, saving names that number, and if it is another
one by then, nothing is saved and the API answers 409.

Removing one also removes the choices of it and the rules that set it. Its transactions go back to
what they would be without those: another rule, or the bank's category.

Automatic labels and the bank only ever use built-in categories. There are no subcategories.

## Storage

| Table or column | Content |
| --- | --- |
| `own_categories` | The owner, a random ID, the name, and in `counts_as` the built-in category from the table above |
| `name_key` in it | The name in small letters with single spaces, derived by the database |
| `own_category_id` in `category_overrides` and `category_rules` | The own category, or null for a built-in one |

The `category` beside `own_category_id` is always what the own one counts as. A foreign key over
both keeps them equal, also when the owner changes how it counts, and removes the choices and
rules together with the category. So the totals only ever see built-in categories, and older code
still counts every transaction correctly. It shows “Other”, “Income” or “Transfer” instead of the
name.

We considered one table with the built-in categories in it as well. Every owner would need a copy
of them, and the bank's categories would have to be looked up there.

An older rule for exactly one merchant name takes only the built-in spending categories, as
before.

The names are in the [export](0022-export-and-deletion.md), are erased with the owner and are
private to them. The [log](0031-activity-log.md) has the random ID and never the name. The demo has
no own categories and does not read the new table or columns, so its database can stay at an older
revision.

## API

Wherever a category is given or returned, it is a built-in one or the ID of an own one. An ID that
is not the owner's is refused with 422, and as a filter it finds nothing.

| Request | Answer |
| --- | --- |
| `GET /v1/categories` | The own categories in alphabetical order |
| `GET /v1/categories/use` | The same, with how many transactions and rules each one has |
| `POST /v1/categories` | Adds one with `name` and `counts_as` |
| `PUT /v1/categories/{id}` | Renames it, or changes how it counts with `agreed_changes` |
| `DELETE /v1/categories/{id}?agreed_changes=` | Removes it |

A name that is taken is a 422 with the type `name_taken`. The download of a list writes the name,
because the ID says nothing in a file.

## Rollout

0. The privacy policy names the categories and keywords that people add. Everyone with an
   account gets an email before this starts for them.
1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0024. It adds a table and two empty columns. Then run this for a website login created
   before it, and again after a downgrade and upgrade:

```sql
GRANT SELECT, INSERT (owner_id, id, name, counts_as), DELETE, UPDATE (name, counts_as)
    ON public.own_categories TO finance_private;
GRANT UPDATE (own_category_id) ON public.category_overrides TO finance_private;
GRANT INSERT (own_category_id), UPDATE (own_category_id) ON public.category_rules
    TO finance_private;
```

   And for the worker's login, if there is one. Run it apart from the first, because one missing
   login undoes everything that is sent together:

```sql
GRANT SELECT (owner_id), DELETE ON public.own_categories TO finance_worker;
CREATE POLICY worker_erases ON public.own_categories AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.erasures e WHERE e.owner_id = own_categories.owner_id
    ));
```

3. Deploy the worker, then the API, then the website. The new API does not work without 0024,
   except for the demo.

## Rollback

Deploy the older website, API and worker. The totals stay right. Until the newer code is back,
transactions in an own category show what it counts as, giving one of them a built-in category
fails without changing anything, and one that the bank replaces, such as a pending charge that
posts, keeps what it counts as but loses the own category. `make db-rollback` at 0024 stops without
changes while any own category is stored, because the names exist nowhere else.
