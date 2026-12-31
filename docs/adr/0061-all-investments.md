# 0061 · All investment accounts together

For [RKI-254](https://linear.app/rkive15/issue/RKI-254). The owner approved these rules on
2026-12-30. They take the rules for one account from [0008](0008-holdings-and-allocation.md) to
several. The code is `combine_holdings` in `financial_core.investments`.

`GET /v1/portfolio` returns it for the signed-in owner, and `GET /v1/demo/portfolio` for the
synthetic one. Nothing is stored, and there is no migration.

## The value

The portfolio's value is every active investment account's latest reported balance, once.
It is the same sum of known USD balances as in [0002](0002-money-and-ownership.md).
Holdings explain it and are never added to it.

- An account without a known balance is left out and named. It is never zero.
- An account in another currency is left out with everything in it, because no exchange
  rate is assumed. It can still be opened on its own.
- Archived accounts count nowhere. That includes a typed-in one that turned out to be a
  bank's account. Net worth still counts it until the bank tells its first balance
  ([0034](0034-typed-in-accounts-at-a-bank.md)). Here the bank's account is named as one
  without a value until then, because the page shows what the accounts themselves report.

## Which positions are one holding

Two positions are the same security only when they have the same security ID. That ID is
computed from the provider's own one and is the same in every account of an owner
([0025](0025-brokerage-holdings.md)). A name or symbol never decides, because both can be
shared or reused.

Three kinds of position keep a row of their own beside the others of that security, because
a sum would misstate them:

| Position | Why it stays apart |
| --- | --- |
| Without a price | A value for some of the units would read as the value of all |
| Priced in another currency | Nothing is converted |
| Short | It would cancel out units that are held elsewhere |

Quantities and values are added exactly. Each account's own price gives its part of the
value, also when two accounts reported on different days. The price per unit is only given
for the whole when all of them have the same one. Every part keeps its quantity, price,
value and time.

Cash is one row, with what each account reported. An account that did not report its cash is
named.

## Shares and coverage

The shares divide the priced holdings and the cash of all counted accounts. Coverage is that
sum divided by the portfolio's value. It is unknown as soon as one account has no known
balance, because its holdings would explain a value that is not in the total. An account that
reports a balance and no holdings lowers it.

For example, a brokerage reports 12,000 USD and a retirement account 21,000. The portfolio is
33,000. The first holds 30 units of a bond fund at 60 and the other 40, so the row reads 70
units and 4,200. When a holding worth 1,200 loses its price, 1,200 of the value stays
unexplained, and nothing gives that amount to the holding.

We considered adding up the answers for each account in the browser. The rules would then be
in two places, and [0001](0001-monorepo-and-local-development.md) keeps them in the core.

## Older API and rollback

The website reads the list of accounts first. If the endpoint is not there or fails, it says so
with a retry, and each account still opens on its own. The demo has one investment account and
never asks for it. Revert the change to go back.
