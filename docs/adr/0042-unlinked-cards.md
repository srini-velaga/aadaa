# 0042 · Payments to a card that isn't linked

Proposed for [RKI-190](https://linear.app/rkive15/issue/RKI-190). It changes
[0007](0007-cash-flow-and-transfers.md#one-sided-card-payments). A card payment without its
other side stays out of spending, because the card's purchases count. When the card isn't
linked there are no purchases, so all of its spending was missing. Now the owner can say, for
one card, that its payments count as spending.

## The money rule

**Nothing counts before the owner says so for that card.** The app asks once per card, in the
[list of what needs review](0007-cash-flow-and-transfers.md#one-list-of-questions), and names how
many payments would change. As in [0030](0030-category-rules.md),
saving names that number, and if it is another one by then, nothing is saved and the API
answers 409.

After a yes, past and new payments to that card count as spending in one category, “Unlinked
cards”, on the day the money left the account. A payment that came back lowers it. This is the
closest figure there is: a payment covers purchases of the month before, and paying part of a
balance counts only that part.

The answer changes only what the bank calls a card payment and what would otherwise count as
nothing. These keep what they have:

- a payment that matched the card's side, or waits for an answer about a possible pair
- a payment with a category that the owner chose for it alone, or that is left out
- pending payments, other currencies, and rows in a card or loan account

No other rule can do this. A keyword rule still never changes what the bank calls a card
payment ([0037](0037-keyword-rules.md)), and nobody can choose “Unlinked cards” as a category.

## When the card is linked later

A payment that matches the card's side shows which linked card it was for. From then on the
card's own purchases count, starting with its first transaction. So payments to it count only
if they are from before that day, and purchases and payments never count for the same days.
Months from before the bank's history keep their figure. A linked card without an answer is
never asked about.

The answer can be taken back at any time, in the details of a payment or in Settings. Taking
it back restores the totals as they were.

## Which payments belong to one card

Those with the same description, without the numbers in it that differ each time, such as
references and dates. The last digits of a card stay part of it, as in “ending in 1234”,
“XXXX1234”, “CRD 1234” or a “1234” that can't be a day or a year. All the other words have to
be the same. Where a reference does not look like one, a card is asked about again. That is
better than giving one card's answer to another card.

## Limits

- Two cards whose payments differ in nothing but such numbers can't be told apart. One answer covers
  both, and if one of them is linked, the other isn't asked about. The owner can still give a
  single payment a category.
- A payment from before the card's history counts even if it came back after the history began.
  The owner can leave it out.
- A card that gets a new name at the bank is asked about again.
- Until the first payment to a newly linked card has matched, its payments still count next to
  its purchases. The two sides usually arrive within days.
- The first payment after the card's history starts can cover purchases from before it. Those
  are missing, because counting it could count purchases twice.
- A row without a category from the bank, such as one from a CSV file, already counts as
  spending. There is nothing to ask.

We considered counting such payments without asking. The missing side is often only late, or
in an account that is about to be linked, so totals would jump up and down again.

## Storage and API

The answer is a row in `category_rules` with the category `unlinked_cards` and the card's name
as its keyword. Exports and deletions cover it already. A keyword can have one ordinary rule
and one answer next to each other. Which payments count is worked out from the whole ledger
each time, after the transfers are matched, and never stored.

- `PUT /v1/transactions/{id}/unlinked-card` takes `counted` and `agreed_payments`, and returns
  every payment to the card.
- A transaction has `unlinked_card` with the number of payments, the answer, whether the card
  is linked by now, and whether it is the newest payment to the card.
- The activity log records it as a rule that was set or removed, without the card's name.

The breakdown of [0041](0041-cash-flow-breakdown.md) has “Unlinked cards” as a category, with
each card as a vendor. The demo has no such question.

## Rollout

1. Make a [backup](../backups.md), and wait until it has succeeded.
2. Apply 0026. It changes a check and the indexes of the small table of rules, and needs no new
   grants.
3. Deploy the worker, then the API, then the website. The older website does not ask, and
   everything in it works. Totals change only once an owner answers.

## Rollback

Older code cannot read the new category, and the ledger of an owner with an answer would fail
to load. So `make db-rollback` at 0026 stops without changes while any answer is stored. Delete
the rows of `category_rules` whose category is `unlinked_cards` first, then deploy the older
website, API and worker. Those payments stay out of spending again, and the questions have to
be answered again after the next update.
