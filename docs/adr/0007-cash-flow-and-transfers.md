# 0007 · Cash flow, transfers and one-sided payments

Proposed for [RKI-35](https://linear.app/rkive15/issue/RKI-35), the calculation
part of [RKI-16](https://linear.app/rkive15/issue/RKI-16). Money and ownership
rules come from [0002](0002-money-and-ownership.md).

## Totals

Owner inflows are positive and outflows negative in every account, including
cards. A category decides what a posted USD row means.

| Category | Inflow | Outflow |
| --- | --- | --- |
| Income | Adds to income | Reverses income |
| Transfer, card payment | Left out | Left out, unless [the card isn't linked](0042-unlinked-cards.md) |
| Received from people | Left out, listed apart | Left out |
| Any spending category | Refund, reduces spending | Adds to spending |
| None | Left out, unclassified | Adds to spending |

A $75 purchase and its $75 card payment give $75 of spending. A $20 refund
makes it $55. A refund counts on the day it posts, so a period can have
negative spending.

An uncategorized inflow could be income, a refund or a card payment, so it is
never guessed. An uncategorized outflow is treated as spending unless it might
be half of a transfer waiting for review.

A row without a category can still show [our own label](0040-automatic-labels.md).

The owner can also [leave out single rows](0019-leaving-transactions-out.md).

Pending rows and other currencies never enter the totals. Their IDs are
returned with the result, as are unclassified and one-sided rows. A zero total
does not prove that an account covered the period. An owner's
category always wins over the provider's, including after recategorization.

## Matching

Two rows can pair automatically only when all of these hold:

- both are posted, in different accounts of the same owner
- the amounts are exactly opposite in the same currency
- the inflow posted at most six calendar days after the outflow, which covers
  three business days across a holiday weekend, or at most three days before it
- both have a transfer or card payment category, and if either says card
  payment then the money arrived on a card
- neither row has another partner that meets the same conditions

Rival partners are returned for review, with no closest-date tie-break. A row with more
than 20 possible partners is not listed with them, because nobody could go through every
combination, and at most the newest 2,000 pairs are listed. Every row of a pair that is
not listed is returned as `unlisted`, unless it is already in review for conflicting
answers. Unlisted rows count like any row in review and never match by themselves. Pairs
also go to review when only one row has a transfer category, when a card payment
appears to arrive somewhere other than a card, or when an uncategorized outflow
meets an inflow that is uncategorized or marked as income. Once a row is matched, its other possible pairs are dropped. An
owner's own income or spending category rules a row out. What the owner's rules call a transfer is
matched after everything else, see [0037](0037-keyword-rules.md#transfers).

A row with a provider income or spending category still counts while its pair is
in review. Callers must show review pairs beside the totals.

A decision accepts or rejects one pair. Reversing a match, automatic or not,
means storing a rejection, so the next calculation does not match it again.
Removing the decision restores the automatic result. The original rows never
change. An accepted pair overrides categories and dates but its rows must still
be exact opposites.

A decision is reported as unapplied, and the rules above decide again, when one
of its rows is missing or pending or when the two are no longer exact opposites.
Other edits to the rows keep the decision. This includes rejections, so a provider row
that returns under a new ID can match again. Storage must carry decisions over
to replacement IDs. If two acceptances claim the same row, neither applies.
Both are reported and returned for review, and their rows never match
automatically until the owner withdraws one. A late row can cause this, so it
must not break the totals.

## One-sided card payments

A card payment without its other row is left out of spending and returned as
one-sided. The same applies to a one-sided transfer.

The missing row may simply not have synced yet, or the card may not be tracked.
Counting the payment would count every purchase twice as soon as the card's own
rows arrive. The cost is that spending on an untracked card is understated, so
callers must show one-sided rows beside the total, if only as a count that opens.
An owner who does not track the card can say so once, and
[its payments count as spending](0042-unlinked-cards.md) until the card is linked. They can
also give a single payment a spending category.

## One list of questions

Added for [RKI-212](https://linear.app/rkive15/issue/RKI-212). No rule changes; the questions
are gathered. `GET /v1/review` returns, for the signed-in owner and the whole history, the pairs
to review, every pair with an answer, and for each card that isn't linked and has no answer its
newest payment. Cash flow says how many such cards there are in `cards_to_review`, so that a total
can lead to them. Transactions is where they are answered; answers are taken back there until the
page is left, and later in a transaction's details. The demo has no such endpoint: its page shows
the pairs of its cash flow without buttons.

## Totals of a filtered list

Added for [RKI-223](https://linear.app/rkive15/issue/RKI-223). No rule changes. Every page of
`GET /v1/transactions` carries `totals` of everything that its filters find. The filters pick from
the rows that cash flow already counted or left out for the whole ledger, so a purchase, refund,
transfer or answer does the same here as in a month. Each page reads the ledger again, so the
newest page has the newest totals.

- `matches` counts transactions, so the two sides of a transfer are two. `moves` says how many
  transfers have both sides among them, because a list shows those as one row.
- `counted` and the reasons in `excluded` add up to `matches`.
- `income`, `spending` and `net` are null when no match counts. That is not zero, which means
  that amounts cancel out or that one of the two sides has none.
- `may_be_transfers` counts the matches that are in a total and in a pair to review.

The website adds nothing up itself. It shows no totals where the API doesn't send them, as an
older demo API does.

## Limits

Transfers with a fee or currency conversion have unequal rows and stay
one-sided. Equal transfers repeated within the date window go to review. A
weekly transfer matches when it arrives on the same day or up to three days
later. Splitting loan and mortgage payments into principal and interest is not
covered. Callers pass only current rows, without those the provider removed.
Persistence and its constraints belong to
[RKI-42](https://linear.app/rkive15/issue/RKI-42).
