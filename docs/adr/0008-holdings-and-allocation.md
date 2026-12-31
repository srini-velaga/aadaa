# 0008 — Holdings, allocation and unpriced assets

Proposed in [RKI-36](https://linear.app/rkive15/issue/RKI-36), part of
[RKI-12](https://linear.app/rkive15/issue/RKI-12), under the
[architecture baseline](https://app.notion.com/p/43f2f46622bb8125adc0e1c1861f9363).
Builds on [ADR 0002](0002-money-and-ownership.md). Several accounts together are in
[ADR 0061](0061-all-investments.md).

## How unpriced assets appear in allocation

List an unpriced position by name and quantity with its value unavailable. Give
it no share and never treat it as zero. Shares divide only the holdings that
have a value, cash included, and add up to exactly 1. State coverage beside
them: the valued holdings divided by the account value the brokerage reported.

For example, an account reports 500 USD. It holds a 300 USD fund, a 50 USD
stock, 50 USD of cash and a bond with no price. The shares are 75%, 12.5% and
12.5%, coverage is 80% and the bond is listed as unpriced. A screen that shows
shares must show coverage and the unpriced list with them, because a fund can
read as 100% of a small valued part.

We considered two alternatives. Dividing by the account value with an "unpriced"
remainder blames the whole gap on the bond, although timing, rounding, other
currencies and unreported cash also cause gaps, and the remainder can be
negative. Using the last known price hides that it is old. Revisit this if
providers supply dated prices we can label as such.

## Coverage rules

- Coverage is unknown when the account value is missing, zero or negative, or
  when the valued holdings sum below zero. It is 0 when nothing has a value.
- Never clamp coverage. Above 1 means the holdings and the reported value
  disagree, usually through rounding or timing. An unpriced short position or
  unreported margin debt does it too. The result carries both dates.
- Full coverage does not prove that everything is priced. Check the unpriced
  and unsupported lists and `cash_unavailable` too.
- Positions priced in another currency are listed as unsupported. No exchange
  rate is assumed.
- Short positions and margin debt keep their negative sign, so other shares can
  exceed 1. With a zero or negative valued total there are no shares. Do not
  draw negative shares as a pie.
- Values are exact Decimals and ratios are exact Fractions. Round only when
  serializing or displaying them.

## Snapshots

A complete snapshot replaces the earlier holdings, so a position it leaves out
is closed. An incomplete one, such as after a failed page, changes nothing. The
earlier holdings keep their own date, which shows that they are old. With no
earlier holdings the result stays unknown rather than empty. A late snapshot
never replaces a newer one, and replaying one gives the same result. Two
complete snapshots with the same instant but different cash, quantities or
prices are rejected, because accepting either would let a replay reopen a closed
position. Row order and security names do not matter. Adapters must date a
correction later than the snapshot it corrects. Instants are stored in UTC.

Adapters must combine lots into one position per security, give prices per
single unit (bonds and options are often quoted differently), leave out rows
with zero quantity and mark a snapshot complete only after its last page.
A snapshot carries cash in the account currency only. Cash in other currencies
is not modeled yet and appears as a coverage gap.

## Account value and balance change

Net worth uses the reported account value once. Positions explain that value.
They are never added to it and never replace it when it is missing.

The difference between two reported values includes deposits, withdrawals and
fees. Call it a balance change, never a return, gain or performance. A return
needs investment activity, which is not modeled yet.

## Rollback

Nothing uses this module yet and there is no migration. Revert the change.
