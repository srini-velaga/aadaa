"""Details that nothing shows yet, ADR 0028. Run by make check-database."""

import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import command
from financial_core.accounts import Money
from postgres import admin, runtime  # noqa: F401
from postgres_changed_accounts import Linked, food, linked  # noqa: F401
from postgres_holdings_sync import (  # noqa: F401
    DOLLARS,
    INDEX,
    NOON,
    Refresher,
    agree,
    held,
    unshared,
)
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CARD,
    CHECKING,
    ask_to_share,
    bank,
    deliver,
    holding,
    keys,
    plaid,
    rows,
    send,
    set_state,
)
from postgres_overview import owners  # noqa: F401
from postgres_sync import CONFIG, upgrade_with_log, worker  # noqa: F401
from sqlalchemy import Engine

from database.models import (
    BalanceSnapshot,
    HoldingRow,
    HoldingSnapshotRow,
    ProviderConnection,
    SecurityRow,
    TransactionRow,
)

ADRS = Path(__file__).parents[2] / "docs/adr"
# Newer updates of a hosted environment, in order.
UPDATES = {
    "0028-provider-details.md": 2,
    "0029-free-bank-links.md": 1,
    "0030-category-rules.md": 2,
    "0037-keyword-rules.md": 1,
    "0039-own-categories.md": 2,
    "0043-alerts.md": 2,
    "0044-recurring-payments.md": 2,
    "0046-card-list.md": 1,
    "0047-card-rewards.md": 2,
    "0048-bill-schedules.md": 2,
    "0055-paydays.md": 2,
    "0056-cash-ahead.md": 2,
    "0057-savings-goals.md": 2,
    "0058-monthly-plan.md": 2,
    "0059-watches.md": 2,
    "0062-account-nicknames.md": 1,
}
DETAILS = {
    "merchant_entity_id": "synthetic-merchant",
    "authorized_date": "2026-12-17",
    "personal_finance_category": {
        "primary": "FOOD_AND_DRINK",
        "detailed": "FOOD_AND_DRINK_GROCERIES",
        "confidence_level": "VERY_HIGH",
    },
}


def card(limit: float | None, **changes: Any) -> dict[str, Any]:
    balances = {"current": 50, "limit": limit, "iso_currency_code": "USD"}
    return CARD | {"balances": balances} | changes


def details(row: TransactionRow) -> tuple[object, ...]:
    return (
        row.authorized_on,
        row.merchant_source_id,
        row.category_detail,
        row.category_confidence,
    )


KNOWN = (
    date(2026, 12, 17),
    "synthetic-merchant",
    "FOOD_AND_DRINK_GROCERIES",
    "VERY_HIGH",
)
UNKNOWN = (None,) * 4


def test_an_update_stores_the_details_and_changes_no_total(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    plain = food(transaction_id="plain", amount=5)
    linked.plaid.history = [food(transaction_id="known"), plain]
    linked.link(CHECKING, card(None))
    seen = linked.total(), linked.spending()
    assert {details(r) for r in rows(admin, TransactionRow)} == {UNKNOWN}
    assert [r.credit_limit for r in rows(admin, BalanceSnapshot)] == [None, None]
    [connection] = rows(admin, ProviderConnection)
    assert connection.access_expires_at is None

    # The same rows again, now with everything that Plaid knows.
    linked.plaid.history = [food(transaction_id="known") | DETAILS, plain]
    linked.plaid.updated = "2026-12-20T13:00:00Z"
    linked.plaid.item().expires = "2027-12-20T12:00:00Z"
    linked.report(CHECKING, card(2000))
    linked.sync_again()
    stored = {r.source_id: details(r) for r in rows(admin, TransactionRow)}
    assert stored == {"known": KNOWN, "plain": UNKNOWN}
    # The balance is the same as before, so only its limit is new.
    limits = [r.credit_limit for r in rows(admin, BalanceSnapshot)]
    assert sorted(limits, key=str) == [Decimal(2000), None]
    [connection] = rows(admin, ProviderConnection)
    assert connection.access_expires_at == datetime(2027, 12, 20, 12, tzinfo=UTC)
    assert (linked.total(), linked.spending()) == seen

    # What Plaid no longer knows is not kept as if it were true.
    linked.plaid.history = [food(transaction_id="known"), plain]
    linked.plaid.updated = "2026-12-20T14:00:00Z"
    linked.plaid.item().expires = None
    linked.report(CHECKING, card(None))
    linked.sync_again()
    assert {details(r) for r in rows(admin, TransactionRow)} == {UNKNOWN}
    assert [r.credit_limit for r in rows(admin, BalanceSnapshot)] == [None, None]
    [connection] = rows(admin, ProviderConnection)
    assert connection.access_expires_at is None


def test_the_details_follow_a_changed_answer(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    # "both" keeps its ID, so combining the accounts finds it in each of them.
    linked.plaid.history = [
        food(transaction_id=id, account_id="card") | DETAILS for id in ("old", "both")
    ]
    [first] = linked.link(card(2000))
    renamed = card(3000, account_id="card-2", name="Main Card")
    linked.report(renamed)
    linked.plaid.history = [
        food(transaction_id=id, account_id="card-2") | DETAILS for id in ("new", "both")
    ]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, None)
    linked.deliver()

    def limits() -> dict[str, Decimal | None]:
        found = rows(admin, BalanceSnapshot)
        return {str(row.account_id): row.credit_limit for row in found}

    assert limits() == {first: 2000, copy: 3000}
    # From here on nothing is fetched again, so the details come from the stored rows.
    set_state(admin, "paused")
    url = f"{linked.url}/possible-copies/{copy}"
    for same_as in (first, None, first):
        linked.send(1, "PUT", url, 200, {"same_as": same_as})
        linked.deliver()
        assert {details(r) for r in rows(admin, TransactionRow)} == {KNOWN}
        assert limits()[first if same_as else copy] == 3000


def snapshots(engine: Engine) -> list[tuple[object, ...]]:
    """The account, loan, cost and its currency of each snapshot, oldest first."""
    query = sa.select(
        HoldingSnapshotRow.account_id,
        HoldingSnapshotRow.margin_loan,
        HoldingRow.cost_basis,
        HoldingRow.cost_currency,
    ).join(
        HoldingRow,
        sa.and_(
            HoldingRow.account_id == HoldingSnapshotRow.account_id,
            HoldingRow.as_of == HoldingSnapshotRow.as_of,
        ),
    )
    with engine.connect() as conn:
        found = conn.execute(query.order_by(HoldingSnapshotRow.as_of)).all()
    return [tuple(row) for row in found]


def test_holdings_keep_what_was_paid_and_borrowed(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = []
    [first] = linked.link(BROKERAGE)
    consent = ask_to_share(linked.send, linked.url.rsplit("/", 1)[1])
    item = linked.plaid.item()
    item.consented.add("investments")
    owing = {"current": 10.5, "iso_currency_code": "USD", "margin_loan_amount": 120.5}
    item.holdings = [
        holding("fund", 2.0, 4.0) | {"cost_basis": 6.25},
        holding("usd", 2.5, 1.0),
    ]
    linked.report(BROKERAGE | {"balances": owing})
    linked.send(1, "POST", f"{linked.url}/investments", 200, {"consent_id": consent})
    before = linked.total()
    linked.deliver()

    def stored() -> dict[str, tuple[object, ...]]:
        """The newest details of each account."""
        return {str(found[0]): found[1:] for found in snapshots(admin)}

    old = Decimal("120.5"), Decimal("6.25"), "USD"
    assert stored() == {first: old}
    [fund] = [r for r in rows(admin, SecurityRow) if r.symbol == "SYNX"]
    assert (fund.type, fund.sector) == ("etf", None)
    assert linked.total() == before

    # The account gets a new ID, and the owner changes the answer about it.
    linked.plaid.updated = "2026-12-21T12:00:00Z"
    linked.report(
        BROKERAGE
        | {"account_id": "ira-2", "name": "Rollover"}
        | {"balances": owing | {"margin_loan_amount": 99}}
    )
    item.holdings = [
        holding("fund", 1.0, 4.0) | {"cost_basis": 3, "account_id": "ira-2"}
    ]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    new = Decimal(99), Decimal(3), "USD"
    assert stored() == {first: new}
    set_state(admin, "paused")
    url = f"{linked.url}/possible-copies/{copy}"
    for same_as in (None, first):
        linked.send(1, "PUT", url, 200, {"same_as": same_as})
        linked.deliver()
        assert stored() == ({first: new} if same_as else {first: old, copy: new})


def test_the_same_moment_with_other_details_is_not_an_error(
    unshared: Refresher,  # noqa: F811
) -> None:
    """The first update after the migration can report a moment that is stored."""
    refresh = unshared
    agree(refresh.runtime, refresh.connection)

    def stored() -> list[tuple[object, ...]]:
        return [found[1:3] for found in snapshots(refresh.admin)]

    assert refresh().holdings_failures == 0
    assert stored() == [(None, None)]
    paid = replace(
        held(replace(INDEX, type="etf", sector="Finance"), "20", "250.10"),
        cost_basis=Money(Decimal("4000"), "USD"),
    )
    dollars, euros = (Money(Decimal("75"), unit) for unit in ("USD", "EUR"))
    for hours, loan in ((0, dollars), (1, dollars), (2, euros)):
        moment = NOON + timedelta(hours=hours)
        refresh.broker.report(moment, paid, held(DOLLARS, "500"))
        reported = refresh.broker.snapshots
        reported["taxable"] = replace(reported["taxable"], margin_loan=loan)
        assert refresh().holdings_failures == 0
        assert len(stored()) == 1 + hours
    # A loan in another currency than the account's is unknown.
    assert stored() == [(None, None), (75, 4000), (None, 4000)]
    [fund] = [r for r in rows(refresh.admin, SecurityRow) if r.symbol == "SYNX"]
    assert (fund.type, fund.sector) == ("etf", "Finance")


def rights(engine: Engine) -> set[tuple[Any, ...]]:
    """What each login may do with each column."""
    with engine.connect() as conn:
        found = conn.exec_driver_sql(
            """
            SELECT r.rolname, c.relname, a.attname, p.name
            FROM pg_class c
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0
                AND NOT a.attisdropped
            CROSS JOIN (VALUES ('finance_private'), ('finance_worker'),
                ('finance_webhooks')) r (rolname)
            CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE')) p (name)
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
                AND has_column_privilege(r.rolname, c.oid, a.attname, p.name)
            """
        )
        return {tuple(row) for row in found}


def test_an_update_keeps_every_row_and_gives_the_same_rights(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = [food(transaction_id="one") | DETAILS]
    linked.link(CHECKING, card(2000))
    fresh = rights(admin)

    command.downgrade(CONFIG, "0015")
    tables = sorted(set(sa.inspect(admin).get_table_names()) - {"alembic_version"})

    def content() -> dict[str, list[dict[str, Any]]]:
        with admin.connect() as conn:
            return {
                table: sorted(
                    conn.scalars(sa.text(f'SELECT to_jsonb(t) FROM "{table}" t')),
                    key=str,
                )
                for table in tables
            }

    before, older = content(), rights(admin)
    command.upgrade(CONFIG, "0016")
    after = content()
    for table in tables:
        kept = [
            {name: row[name] for name in old}
            for old, row in zip(before[table], after[table], strict=True)
        ]
        assert kept == before[table]
        for old, row in zip(before[table], after[table], strict=True):
            assert not any(row[name] is not None for name in row.keys() - old.keys())
    command.upgrade(CONFIG, "head")
    assert older < fresh

    # An update of a hosted environment runs exactly what the ADRs say.
    for name, blocks in UPDATES.items():
        text = (ADRS / name).read_text()
        # Those that change what a login may do, and not one person's numbers.
        statements = re.findall(r"```sql\n((?!UPDATE).*?)```", text, re.S)
        assert len(statements) == blocks
        with admin.begin() as conn:
            for block in statements:
                conn.exec_driver_sql(block)
    upgrade_with_log(admin)
    assert rights(admin) == fresh
    # And everything still works.
    linked.sync_again()
    assert {details(r) for r in rows(admin, TransactionRow)} == {KNOWN}
