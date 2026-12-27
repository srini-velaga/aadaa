"""Work out what each person costs a month. See ADR 0033."""

import argparse
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Connection, func, select, text

from database.connection import service_engine
from database.models import CostMonth, DeletedAccountCost
from database.usage import LOGIN

# Reports from other customers of Plaid, which publishes no prices. The real ones are
# private and belong only into the settings below.
ESTIMATE = Decimal("0.30")
BANK_PRICE = "PLAID_TRANSACTIONS_PRICE"
INVESTMENTS_PRICE = "PLAID_INVESTMENTS_PRICE"
# What a plan costs a month. The free ones cost nothing.
PLANS = {
    "supabase": "SUPABASE_PRICE",
    "vercel": "VERCEL_PRICE",
    "resend": "RESEND_PRICE",
}

UNUSED = timedelta(days=30)
MEGABYTE = 1_000_000


@dataclass(frozen=True)
class Limit:
    """What a free plan allows, and where its use can be seen."""

    name: str
    most: int
    unit: str
    where: str


DATABASE_SIZE = Limit("Supabase database", 500, "MB", "")
LIMITS = {
    "supabase-traffic": Limit(
        "Supabase traffic", 5, "GB a month", "https://supabase.com/dashboard"
    ),
    "vercel-requests": Limit(
        "Vercel requests", 1_000_000, "a month", "https://vercel.com/dashboard/usage"
    ),
    "vercel-traffic": Limit(
        "Vercel traffic", 100, "GB a month", "https://vercel.com/dashboard/usage"
    ),
    "gmail-emails": Limit(
        "Gmail emails", 500, "on one day", "https://mail.google.com/mail/#sent"
    ),
}


@dataclass(frozen=True)
class Counts:
    banks: int = 0
    investments: int = 0
    updates: int = 0


@dataclass(frozen=True)
class Costs:
    """One month. The totals include the accounts that were deleted."""

    month: date
    total: Counts
    bank_price: Decimal
    investments_price: Decimal
    estimated: bool
    google: Decimal
    plans: Mapping[str, Decimal]
    plaid_bill: Decimal | None
    people: Mapping[UUID, Counts]
    saved: bool

    def plaid(self, counts: Counts) -> Decimal:
        return (
            counts.banks * self.bank_price + counts.investments * self.investments_price
        )

    def google_share(self, counts: Counts) -> Decimal:
        """By bank updates, because they are what keeps Google busy."""
        if not self.total.updates:
            return Decimal(0)
        return self.google * counts.updates / self.total.updates

    @property
    def deleted(self) -> Counts:
        """What the totals hold that belongs to nobody any more."""
        people = self.people.values()
        return Counts(
            self.total.banks - sum(c.banks for c in people),
            self.total.investments - sum(c.investments for c in people),
            self.total.updates - sum(c.updates for c in people),
        )


def _price(name: str) -> Decimal | None:
    given = os.getenv(name)
    return _amount(given) if given else None


def _amount(given: str) -> Decimal:
    try:
        amount = Decimal(given)
    except InvalidOperation:
        amount = Decimal(-1)
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"Not an amount in USD: {given}")
    return amount


def load_people(conn: Connection, month: date) -> dict[UUID, Counts]:
    """Count from the records of the accounts that still exist."""
    rows = conn.execute(
        text("""
            SELECT owner_id, sum(banks)::int AS banks,
                sum(investments)::int AS investments, sum(updates)::int AS updates
            FROM (
                SELECT owner_id, 1 AS banks, investments::int, 0 AS updates
                FROM finance_costs.bank_months WHERE month = :month
                UNION ALL
                SELECT owner_id, 0, 0, updates
                FROM finance_costs.update_months WHERE month = :month
            ) counted
            GROUP BY owner_id ORDER BY owner_id
        """),
        {"month": month},
    )
    return {r.owner_id: Counts(r.banks, r.investments, r.updates) for r in rows}


def load_costs(
    conn: Connection,
    month: date,
    google: Decimal = Decimal(0),
    plaid_bill: Decimal | None = None,
) -> Costs:
    """A month that was saved keeps its prices and its totals."""
    people = load_people(conn, month)
    saved = conn.execute(
        select(CostMonth.__table__).where(CostMonth.month == month)
    ).one_or_none()
    if saved:
        return Costs(
            month=month,
            total=Counts(saved.banks, saved.investments, saved.updates),
            bank_price=saved.bank_price,
            investments_price=saved.investments_price,
            estimated=False,
            google=saved.google,
            plans={plan: getattr(saved, plan) for plan in PLANS},
            plaid_bill=saved.plaid_bill,
            people=people,
            saved=True,
        )
    gone = conn.execute(
        select(DeletedAccountCost.__table__).where(DeletedAccountCost.month == month)
    ).one_or_none()
    everyone = [*people.values()]
    if gone:
        everyone.append(Counts(gone.banks, gone.investments, gone.updates))
    prices = (_price(BANK_PRICE), _price(INVESTMENTS_PRICE))
    return Costs(
        month=month,
        total=Counts(
            sum(c.banks for c in everyone),
            sum(c.investments for c in everyone),
            sum(c.updates for c in everyone),
        ),
        bank_price=ESTIMATE if prices[0] is None else prices[0],
        investments_price=ESTIMATE if prices[1] is None else prices[1],
        estimated=None in prices,
        google=google,
        plans={plan: _price(name) or Decimal(0) for plan, name in PLANS.items()},
        plaid_bill=plaid_bill,
        people=people,
        saved=False,
    )


def save_costs(conn: Connection, costs: Costs) -> None:
    """Keep the totals of a month that is over. It fails if they are saved already."""
    conn.execute(
        sa.insert(CostMonth).values(
            month=costs.month,
            banks=costs.total.banks,
            investments=costs.total.investments,
            updates=costs.total.updates,
            bank_price=costs.bank_price,
            investments_price=costs.investments_price,
            google=costs.google,
            plaid_bill=costs.plaid_bill,
            **costs.plans,
        )
    )


def load_unused(conn: Connection) -> dict[UUID, date | None]:
    """People with a bank that costs money now, and the last day on which they did
    something in aadaa, if that is more than 30 days ago or not recorded."""
    rows = conn.execute(
        text("""
            SELECT b.owner_id, max(u.at) AS last
            FROM (
                SELECT DISTINCT owner_id FROM finance_costs.banks
                WHERE ended_at IS NULL
            ) b
            LEFT JOIN (
                SELECT owner_id, happened_at AS at FROM public.activity_events
                WHERE written_by = 'app'
                UNION ALL SELECT owner_id, opened_at FROM public.page_openings
            ) u ON u.owner_id = b.owner_id
            GROUP BY b.owner_id
            HAVING coalesce(max(u.at) < :since, true)
            ORDER BY b.owner_id
        """),
        {"since": datetime.now(UTC) - UNUSED},
    )
    return {row.owner_id: row.last and row.last.date() for row in rows}


def _usd(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def _lines(
    costs: Costs,
    unused: Mapping[UUID, date | None],
    unconfirmed: int,
    size: int,
    used: Mapping[str, Decimal],
) -> list[str]:
    def row(name: str, counts: Counts) -> str:
        return (
            f"{name:<37}{counts.banks:>6}{counts.investments:>13}"
            f"{_usd(costs.plaid(counts)):>10}{_usd(costs.google_share(counts)):>10}"
        )

    over = costs.month < datetime.now(UTC).date().replace(day=1)
    state = "saved" if costs.saved else "not saved" if over else "so far"
    plaid = costs.plaid(costs.total)
    paid_anyway = costs.google + sum(costs.plans.values())
    lines = [f"{costs.month:%Y-%m}, {state}, in USD"]
    if costs.estimated:
        lines.append("Plaid's prices are estimates, not what your contract says.")
    lines += [
        "",
        f"{'Person':<37}{'Banks':>6}{'Investments':>13}{'Plaid':>10}{'Google':>10}",
        *(row(str(owner), counts) for owner, counts in costs.people.items()),
    ]
    if costs.deleted != Counts():
        lines.append(row("Accounts deleted since", costs.deleted))
    lines += [
        row("Total", costs.total),
        "",
        f"Added by people (Plaid): {_usd(plaid)}",
        f"Paid anyway: {_usd(paid_anyway)} (Google {_usd(costs.google)}, "
        + ", ".join(f"{p.title()} {_usd(cost)}" for p, cost in costs.plans.items())
        + ")",
        f"Together: {_usd(plaid + paid_anyway)}",
    ]
    if costs.plaid_bill is not None:
        difference = costs.plaid_bill - plaid
        lines.append(
            f"Plaid's bill: {_usd(costs.plaid_bill)}, which is "
            + (
                "the same"
                if not round(difference, 2)
                else f"{_usd(abs(difference))} "
                + ("more" if difference > 0 else "less")
                + " than counted here"
            )
        )
    if unconfirmed:
        lines.append(
            f"{unconfirmed} disconnected banks may still cost money, because Plaid "
            "never confirmed the end. They are counted. See docs/alerts.md"
        )
    lines += ["", "Banks linked, but aadaa not used for 30 days:"]
    lines += [
        f"{owner}  last use {last or 'is not recorded'}"
        for owner, last in unused.items()
    ] or ["nobody"]
    lines += ["", "Free plans:", _limit(DATABASE_SIZE, Decimal(size) / MEGABYTE)]
    return lines + [_limit(limit, used.get(key)) for key, limit in LIMITS.items()]


def _limit(limit: Limit, used: Decimal | None) -> str:
    most = f"{limit.most:,} {limit.unit}"
    if used is None:
        return f"{limit.name}: up to {most}, see {limit.where}"
    return f"{limit.name}: {used:,.1f} of {most} ({used / limit.most:.0%})"


def _month(given: str) -> date:
    return datetime.strptime(given, "%Y-%m").date()


def _used(given: str) -> tuple[str, Decimal]:
    name, _, amount = given.partition("=")
    if name not in LIMITS:
        raise ValueError(f"Not one of {', '.join(LIMITS)}")
    return name, _amount(amount)


def main(args: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Print what each person costs.")
    this = datetime.now(UTC).date().replace(day=1)
    parser.add_argument("month", type=_month, nargs="?", default=this, help="YYYY-MM")
    bill = "What %s asks for that month, in USD"
    parser.add_argument(
        "--google-bill", type=_amount, metavar="USD", help=bill % "Google"
    )
    parser.add_argument(
        "--plaid-bill", type=_amount, metavar="USD", help=bill % "Plaid"
    )
    parser.add_argument(
        "--used",
        type=_used,
        action="append",
        default=[],
        metavar="NAME=NUMBER",
        help=f"What the service shows. One of {', '.join(LIMITS)}",
    )
    parser.add_argument(
        "--save", action="store_true", help="Keep a month that is over as it is now"
    )
    given = parser.parse_args(args)
    if given.month > this:
        parser.error("This month has not begun")
    if given.save and given.month == this:
        parser.error("Only a month that is over can be saved")
    # Nothing can be added to a saved month later.
    if given.save and None in (given.google_bill, given.plaid_bill):
        parser.error("Give --google-bill and --plaid-bill too, also if one is 0")
    engine = service_engine(LOGIN, os.environ["USAGE_DB_PASSWORD"])
    try:
        with engine.begin() as conn:
            # From one moment, because a deletion moves numbers to another table.
            conn.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ WRITE")
            )
            google = given.google_bill or Decimal(0)
            costs = load_costs(conn, given.month, google, given.plaid_bill)
            if costs.saved and (
                given.save or (given.google_bill, given.plaid_bill) != (None, None)
            ):
                parser.error("This month is saved already and doesn't change any more")
            if given.save and costs.estimated:
                parser.error(f"Set {BANK_PRICE} and {INVESTMENTS_PRICE} first")
            if given.save:
                save_costs(conn, costs)
                costs = load_costs(conn, given.month)
            unconfirmed = conn.scalar(
                text("""
                    SELECT count(*) FROM finance_costs.bank_months
                    WHERE unconfirmed AND month = :month
                """),
                {"month": given.month},
            )
            size = conn.scalar(select(func.pg_database_size(func.current_database())))
            lines = _lines(
                costs, load_unused(conn), unconfirmed or 0, size or 0, dict(given.used)
            )
    finally:
        engine.dispose()
    print("\n".join(lines))


if __name__ == "__main__":
    main()
