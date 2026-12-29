# 0053 · What made a month different

For [RKI-227](https://linear.app/rkive15/issue/RKI-227). The [review of a month](0052-monthly-review.md)
names the largest changes from the month before and what is behind each. The code is
`financial_core.what_changed`. The screen is [What changed](../design.md#trends) in Trends, Review.

It adds up and compares. It never guesses why something changed, and it sends no alert.

## What is said

The owner of aadaa decided on 2026-12-29: a change of **$50 or more** is said, up to **three**, the
largest first. There is no percentage rule. Smaller ones stay in the details.

A change is one of these:

- **Kept**, with what income and spending did: $300 more income and $120 less spending are $420 more.
- **Income** as a whole.
- **Spending in one category**, as the [breakdown](0041-cash-flow-breakdown.md) has it.

Everything below is our own detail.

- **Nothing twice.** What was kept is made of the others. It is left out when the rest of it, after one
  other change that is said, is under $50. So $145 more for dining is not also “You kept $145 less”.
- **Ties** go in the order kept, income, spending, then by the name of the category.
- **One name.** A payer or merchant is named below a change when it made up at least half of it in the
  same direction. “Accounted for $112” leaves $33 for everyone else, which the details show. When the
  others went the other way, both are said: “Corner Café +$200.00, others -$55.00”.
- **Several texts.** Where the texts of one name differ, only the words that all of them begin with
  are said, such as “AMAZON”. “PAYPAL” alone names nobody. The details use the same words.
- **Without a name.** When a transaction in that category, or in that income, has no name in either
  month, nobody is named. It could belong to any of them. Nor is anyone for checks, cash, deposits and
  cards that aren't linked, in whatever category, where the text does not say who it was.

## It is the comparison of Cash flow

- Both months, the categories, refunds, credits, transfers and rows that the owner left out are those
  of the breakdown. A category opens it in Compare, with the merchants and purchases of both months.
- The details have both months side by side: every payer adds up to the income and every category to
  the spending.
- It is there only when the review compares the two months at all. A missing account, a new one, an
  unsaved transaction or a month without transactions in between leaves it out.
- Nothing is stored, so another category, a late row or an answer changes it on the next read.

## Limits of this

- A merchant is the same one when its name is equal without store and reference numbers, as in the
  breakdown. One that changes its name reads as one that stopped and another that began. The category is
  still right, and Compare lists both.
- Whether a text only says how something was paid is known from a list of words. A bank's own
  abbreviation that isn't on it reads as a name. A shop called Cash Store reads as none. The amounts are still right.
- A rent that is paid on the 31st and then on the 1st reads as a rise and a fall.
- Transactions that still wait for an answer are in neither month. The review says so above.
- Changes of investments are not explained. Net worth stays a line of its own.

## API

`GET /v1/recaps` and `GET /v1/demo/recaps` have `parts` in the `change` of each month: the headlines,
the threshold, every payer and every category. It is null when the breakdown has no comparison.

## Rollout and rollback

There is no migration. Deploy the API, then the website. With an API that has no `parts` yet, Review
works without What changed. To roll back, deploy the older website, then the older API.
