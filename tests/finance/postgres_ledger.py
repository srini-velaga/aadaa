"""Ledger storage against a fresh PostgreSQL container. Run by make check-database."""

from bisect import bisect
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from random import Random
from secrets import token_hex
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from financial_core.accounts import Money
from financial_core.cash_flow import (
    TransferDecision,
    TransferPair,
    cash_flow,
    match_transfers,
)
from financial_core.ledger import LABELS, Category, Transaction
from postgres import add_account, admin, runtime  # noqa: F401
from sqlalchemy import Connection, Engine, select, text

from database.balances import accounts_on
from database.connection import maintenance_url, owner_transaction
from database.demo import DEMO, reader_engine
from database.history import BROKERAGE, seed_history
from database.ledger import (
    Change,
    Move,
    Record,
    Remove,
    answer_transfer,
    apply_changes,
    apply_one,
    load_ledger,
    record_transaction,
    remove_transaction,
    set_category,
    set_left_out,
)
from database.models import (
    AccountRow,
    Base,
    CategoryOverride,
    LeftOutTransaction,
    TransactionRow,
    TransferLink,
)
from database.provision_demo import provision
from database.seed import SECOND, seed

LEDGER = (TransactionRow, CategoryOverride, TransferLink)
ANSWERS = (*LEDGER[1:], LeftOutTransaction)
CHECKING, CARD = UUID(int=701), UUID(int=702)
DAY = date(2026, 3, 1)
CONFIG = Config("database/alembic.ini")


def state(error: pytest.ExceptionInfo[sa.exc.DBAPIError]) -> str | None:
    return getattr(error.value.orig, "sqlstate", None)


def add_accounts(conn: Connection, owner: UUID) -> None:
    add_account(conn, owner, CHECKING.int, kind="checking")
    add_account(conn, owner, CARD.int, kind="credit_card")


def record(
    conn: Connection, owner: UUID, source_id: str, amount: str = "-75", **values: Any
) -> UUID:
    return record_transaction(
        conn,
        **{
            "owner_id": owner,
            "account_id": CHECKING,
            "source_id": source_id,
            "currency": "USD",
            "amount": Decimal(amount),
            "posted_on": DAY,
            "pending": False,
            "merchant": "Synthetic shop",
            "provider_category": Category.SHOPPING,
            **values,
        },
    )


def add_long_history(conn: Connection, owner: UUID, count: int = 20_000) -> None:
    """Add many transactions at once. Together they come to -count cents."""
    row = dict(
        owner_id=owner,
        account_id=CHECKING,
        currency="USD",
        amount=Decimal("-0.01"),
        posted_on=DAY,
        pending=False,
        merchant="Synthetic long history",
    )
    conn.execute(
        sa.insert(TransactionRow),
        [row | {"id": uuid4(), "source_id": f"long-{n}"} for n in range(count)],
    )


def everything(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Every row but the activity log, which grows with each change and sign-in."""
    with engine.connect() as conn:
        return {
            t.name: sorted((tuple(r) for r in conn.execute(select(t))), key=repr)
            for t in Base.metadata.tables.values()
            if t.name != "activity_events"
        }


def test_two_owners_never_share_ledger_rows(runtime: Engine) -> None:  # noqa: F811
    saved: dict[UUID, tuple[UUID, UUID]] = {}
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            # Both owners use the same source IDs without affecting each other.
            out = record(conn, owner, "a", provider_category=Category.TRANSFER)
            back = record(conn, owner, "b", "75", account_id=CARD)
            conn.execute(
                sa.insert(CategoryOverride).values(
                    owner_id=owner, transaction_id=back, category="card_payment"
                )
            )
            conn.execute(
                sa.insert(TransferLink).values(
                    owner_id=owner, outflow_id=out, inflow_id=back, accepted=True
                )
            )
            assert set_left_out(conn, owner, out, True)
            saved[owner] = out, back
    for owner, other in ((DEMO, SECOND), (SECOND, DEMO)):
        out, back = saved[other]
        with owner_transaction(runtime, owner) as conn:
            for model in (*LEDGER, LeftOutTransaction):
                assert set(conn.scalars(select(model.owner_id))) == {owner}
                assert not conn.execute(
                    sa.delete(model)
                    .where(model.owner_id == other)
                    .returning(model.owner_id)
                ).all()
            assert load_ledger(conn, other) == ([], [])
            rows, decisions = load_ledger(conn, owner)
            assert {r.id for r in rows} == set(saved[owner])
            assert {r.id for r in rows if r.left_out} == {saved[owner][0]}
            assert not set_left_out(conn, owner, out, False)
            assert decisions == [TransferDecision(TransferPair(*saved[owner]), True)]
        # Writing as the other owner, or pointing at their rows, must fail.
        writes: list[tuple[sa.Insert, str]] = [
            (
                sa.insert(CategoryOverride).values(
                    owner_id=other, transaction_id=out, category="other"
                ),
                "42501",
            ),
            (
                sa.insert(CategoryOverride).values(
                    owner_id=owner, transaction_id=out, category="other"
                ),
                "23503",
            ),
            (
                sa.insert(LeftOutTransaction).values(
                    owner_id=other, transaction_id=back
                ),
                "42501",
            ),
            (
                sa.insert(LeftOutTransaction).values(
                    owner_id=owner, transaction_id=out
                ),
                "23503",
            ),
            (
                sa.insert(TransferLink).values(
                    owner_id=owner,
                    outflow_id=saved[owner][0],
                    inflow_id=back,
                    accepted=True,
                ),
                "23503",
            ),
        ]
        for statement, expected in writes:
            with (
                pytest.raises(sa.exc.DBAPIError) as error,
                owner_transaction(runtime, owner) as conn,
            ):
                conn.execute(statement)
            assert state(error) == expected
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(runtime, owner) as conn,
        ):
            record(conn, other, "c")
        assert state(error) == "42501"
    with runtime.connect() as conn:
        assert not any(
            conn.execute(select(model)).all() for model in (*LEDGER, *ANSWERS)
        )


def test_storage_rejects_invalid_rows(runtime: Engine) -> None:  # noqa: F811
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        # The same source ID in another account is a different transaction.
        assert record(conn, DEMO, "a", account_id=CARD) != row
        for category in (None, *(set(Category) - LABELS)):
            record(conn, DEMO, f"{category}", provider_category=category)
        precise = record(conn, DEMO, "precise", "-1.23456789123456789")
        rows = {r.id: r for r in load_ledger(conn, DEMO)[0]}
        assert rows[precise].amount.amount == Decimal("-1.23456789123456789")
    values = dict(
        owner_id=DEMO,
        id=uuid4(),
        account_id=CHECKING,
        source_id="new",
        currency="USD",
        amount=Decimal(1),
        posted_on=DAY,
        pending=False,
    )
    override = dict(owner_id=DEMO, transaction_id=row, category="other")
    link = dict(owner_id=DEMO, outflow_id=row, inflow_id=row, accepted=True)
    invalid: list[tuple[type[Base], dict[str, Any], str]] = [
        (TransactionRow, values | {"source_id": "a"}, "23505"),
        (TransactionRow, values | {"source_id": ""}, "23514"),
        (TransactionRow, values | {"source_id": None}, "23502"),
        (TransactionRow, values | {"predecessor_source_id": "new"}, "23514"),
        (TransactionRow, values | {"predecessor_source_id": ""}, "23514"),
        (TransactionRow, values | {"currency": "EUR"}, "23503"),
        (TransactionRow, values | {"account_id": UUID(int=799)}, "23503"),
        (TransactionRow, values | {"amount": Decimal("NaN")}, "23514"),
        (TransactionRow, values | {"amount": Decimal("Infinity")}, "23514"),
        (TransactionRow, values | {"amount": None}, "23502"),
        (TransactionRow, values | {"provider_category": "salary"}, "23514"),
        (TransactionRow, values | {"provider_category": "sent_to_people"}, "23514"),
        (CategoryOverride, override | {"category": "salary"}, "23514"),
        (CategoryOverride, override | {"category": None}, "23502"),
        (TransferLink, link, "23514"),
        (TransferLink, link | {"inflow_id": precise, "accepted": None}, "23502"),
    ]
    for model, row_values, expected in invalid:
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(runtime, DEMO) as conn,
        ):
            conn.execute(sa.insert(model).values(**row_values))
        assert state(error) == expected, row_values


def test_newest_first_pages_use_the_index(runtime: Engine) -> None:  # noqa: F811
    key = sa.tuple_(TransactionRow.posted_on, TransactionRow.id)
    newest = (
        select(TransactionRow.posted_on, TransactionRow.id)
        .order_by(TransactionRow.posted_on.desc(), TransactionRow.id.desc())
        .limit(3)
    )
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            for i in range(10):
                record(conn, owner, str(i), posted_on=date(2026, 3, 1 + i // 5))
    with owner_transaction(runtime, DEMO) as conn:
        query = newest.where(TransactionRow.owner_id == DEMO)
        seen: list[tuple[date, UUID]] = []

        def after(last: tuple[date, UUID]) -> sa.Select[tuple[date, UUID]]:
            return query.where(key < sa.tuple_(*map(sa.literal, last)))

        while page := conn.execute(after(seen[-1]) if seen else query).all():
            seen += [(r.posted_on, r.id) for r in page]
            # A new row at the top must not shift the pages below it.
            record(conn, DEMO, f"late {len(seen)}", posted_on=date(2026, 4, 1))
        assert len(seen) == len(set(seen)) == 10
        assert seen == sorted(seen, reverse=True)
        conn.exec_driver_sql("SET LOCAL enable_seqscan = off")
        conn.exec_driver_sql("SET LOCAL enable_bitmapscan = off")
        compiled = after(seen[4]).compile(
            dialect=runtime.dialect, compile_kwargs={"literal_binds": True}
        )
        plan = "\n".join(conn.exec_driver_sql(f"EXPLAIN {compiled}").scalars())
        assert "transactions_newest" in plan and "Sort" not in plan


def test_replacement_keeps_the_owners_answers(runtime: Engine) -> None:  # noqa: F811
    # The demo owner goes last, so the IDs below are theirs.
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            transfer = {"provider_category": Category.TRANSFER}
            pending = record(conn, owner, "pending", pending=True, **transfer)
            other = record(conn, owner, "in", "75", account_id=CARD, **transfer)
            spare = record(conn, owner, "spare", "75", account_id=CARD, **transfer)
            conn.execute(
                sa.insert(CategoryOverride).values(
                    owner_id=owner, transaction_id=pending, category="transfer"
                )
            )
            conn.execute(
                sa.insert(TransferLink),
                [
                    dict(
                        owner_id=owner,
                        outflow_id=pending,
                        inflow_id=inflow,
                        accepted=accepted,
                    )
                    for inflow, accepted in ((other, True), (spare, False))
                ],
            )
    replay: list[tuple[str, dict[str, Any]]] = [
        ("pending", {"pending": True}),
        ("posted", {"predecessor_source_id": "pending"}),
    ]
    with owner_transaction(runtime, DEMO) as conn:
        first = None
        # Repeated and out-of-order deliveries all end in the same place.
        for events in (replay[1:], replay, replay[::-1], replay[:1]):
            for source_id, values in events:
                record(conn, DEMO, source_id, **values)
            rows, decisions = load_ledger(conn, DEMO)
            current = {r.id: r for r in rows}
            assert len(current) == 3 and pending not in current
            [posted] = current.keys() - {other, spare}
            first = first or posted
            assert posted == first
            # The provider now says shopping, but the owner's answer still wins.
            assert current[posted].provider_category == Category.SHOPPING
            assert current[posted].category == Category.TRANSFER
            assert {(d.pair, d.accepted) for d in decisions} == {
                (TransferPair(posted, other), True),
                (TransferPair(posted, spare), False),
            }
            assert all(type(d.accepted) is bool for d in decisions)
            accounts = accounts_on(conn, DEMO, DAY)
            matches = match_transfers(DEMO, accounts, rows, decisions)
            assert matches.matched == (TransferPair(posted, other),)
            assert not matches.unapplied and not matches.review
            assert conn.scalar(select(sa.func.count()).select_from(TransactionRow)) == 4
        # Reversing the match is one update and touches neither transaction.
        conn.execute(
            sa.update(TransferLink)
            .where(TransferLink.inflow_id == other)
            .values(accepted=False)
        )
        rows, decisions = load_ledger(conn, DEMO)
        assert not match_transfers(DEMO, accounts, rows, decisions).matched
    # The other owner used the same source IDs and kept the pending row.
    with owner_transaction(runtime, SECOND) as conn:
        rows, decisions = load_ledger(conn, SECOND)
        assert len(rows) == 3 and [r.pending for r in rows].count(True) == 1
        assert len(decisions) == 2


def test_replacement_that_arrives_before_its_pending_row(
    runtime: Engine,  # noqa: F811
) -> None:
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        posted = record(conn, DEMO, "posted", predecessor_source_id="pending")
        record(conn, DEMO, "pending", pending=True)
        # The same source ID in another account is unrelated.
        card = record(conn, DEMO, "pending", account_id=CARD)
        assert {r.id for r in load_ledger(conn, DEMO)[0]} == {posted, card}


def answers(
    conn: Connection, owner: UUID
) -> tuple[dict[UUID, Category | None], dict[TransferPair, bool]]:
    rows, decisions = load_ledger(conn, owner)
    return (
        {r.id: r.user_category for r in rows},
        {d.pair: d.accepted for d in decisions},
    )


def test_an_answer_for_the_replacement_wins(runtime: Engine) -> None:  # noqa: F811
    """Replaces the inflow, so both sides of a link are known to move."""
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        out, spare = record(conn, DEMO, "out"), record(conn, DEMO, "spare")
        old = record(conn, DEMO, "old", "75", account_id=CARD, pending=True)
        new = record(conn, DEMO, "new", "75", account_id=CARD)
        unrelated = record(conn, DEMO, "old", pending=True)
        assert set_category(conn, DEMO, old, Category.TRANSFER)
        assert set_category(conn, DEMO, new, Category.CARD_PAYMENT)
        assert answer_transfer(conn, DEMO, TransferPair(out, old), True)
        assert answer_transfer(conn, DEMO, TransferPair(spare, old), True)
        assert answer_transfer(conn, DEMO, TransferPair(out, new), False)
        # The two versions of one row can never be a transfer to each other.
        assert answer_transfer(conn, DEMO, TransferPair(new, old), True)
        assert not answer_transfer(conn, DEMO, TransferPair(new, new), True)
        link = {"account_id": CARD, "predecessor_source_id": "old"}
        assert record(conn, DEMO, "new", "75", **link) == new
        categories, links = answers(conn, DEMO)
        assert links == {TransferPair(out, new): False, TransferPair(spare, new): True}
        assert categories == {
            out: None,
            spare: None,
            unrelated: None,
            new: Category.CARD_PAYMENT,
        }
        # An edit that leaves the predecessor out does not bring it back.
        record(conn, DEMO, "new", "75", account_id=CARD)
        record(conn, DEMO, "old", "75", account_id=CARD, pending=True)
        assert answers(conn, DEMO) == (categories, links)


def test_withdrawn_and_chained_replacements(runtime: Engine) -> None:  # noqa: F811
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        pending = record(conn, DEMO, "pending", pending=True)
        set_category(conn, DEMO, pending, Category.HEALTH)
        posted = record(conn, DEMO, "posted", predecessor_source_id="pending")
        assert answers(conn, DEMO)[0] == {posted: Category.HEALTH}
        remove_transaction(conn, DEMO, CHECKING, "posted")
        record(conn, DEMO, "pending", pending=True)
        assert answers(conn, DEMO)[0] == {pending: Category.HEALTH}
        record(conn, DEMO, "posted", predecessor_source_id="pending")
        assert answers(conn, DEMO)[0] == {posted: Category.HEALTH}
        # The last link of a chain can arrive before the middle one.
        last = record(conn, DEMO, "last", predecessor_source_id="middle")
        record(conn, DEMO, "middle", predecessor_source_id="posted")
        assert answers(conn, DEMO)[0] == {last: Category.HEALTH}
        # Replaying the oldest, with the middle one withdrawn, adds no charge.
        remove_transaction(conn, DEMO, CHECKING, "middle")
        record(conn, DEMO, "pending", pending=True)
        record(conn, DEMO, "posted", predecessor_source_id="pending")
        assert answers(conn, DEMO)[0] == {last: Category.HEALTH}


def test_a_reissued_posted_row_keeps_the_answers(
    runtime: Engine,  # noqa: F811
) -> None:
    """The source withdraws a posted row and names the same pending one again."""
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            for removed_last in (True, False):
                pending, first, again = (f"{n} {removed_last}" for n in "abc")
                old = record(conn, owner, pending, pending=True)
                back = record(conn, owner, pending, "75", account_id=CARD)
                set_category(conn, owner, old, Category.HEALTH)
                answer_transfer(conn, owner, TransferPair(old, back), False)
                link = {"predecessor_source_id": pending}
                record(conn, owner, first, **link)
                remove_transaction(conn, owner, CHECKING, pending)
                if not removed_last:
                    remove_transaction(conn, owner, CHECKING, first)
                    assert set(answers(conn, owner)[0]) >= {back}
                new = record(conn, owner, again, **link)
                if removed_last:
                    remove_transaction(conn, owner, CHECKING, first)
                categories, links = answers(conn, owner)
                assert categories[new] == Category.HEALTH
                assert links[TransferPair(new, back)] is False
            assert len(categories) == 4 and len(links) == 2


def test_a_corrected_predecessor_frees_the_old_one(
    runtime: Engine,  # noqa: F811
) -> None:
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        wrong = record(conn, DEMO, "wrong", pending=True)
        right = record(conn, DEMO, "right", pending=True)
        posted = record(conn, DEMO, "posted", predecessor_source_id="wrong")
        assert set(answers(conn, DEMO)[0]) == {right, posted}
        record(conn, DEMO, "posted", predecessor_source_id="right")
        assert set(answers(conn, DEMO)[0]) == {wrong, posted}


def test_redelivery_updates_every_fact(runtime: Engine) -> None:  # noqa: F811
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a", pending=True)
        changed = record(
            conn,
            DEMO,
            "a",
            "-80.5",
            posted_on=date(2026, 3, 4),
            pending=False,
            merchant=None,
            provider_category=Category.DINING,
        )
        assert load_ledger(conn, DEMO)[0] == [
            Transaction(
                owner_id=DEMO,
                id=row,
                account_id=CHECKING,
                amount=Money(Decimal("-80.5"), "USD"),
                posted_on=date(2026, 3, 4),
                pending=False,
                merchant=None,
                provider_category=Category.DINING,
            )
        ]
        assert changed == row


def test_a_load_sees_one_moment(runtime: Engine) -> None:  # noqa: F811
    """A sync that commits during a load must not split rows from answers."""
    engine = sa.create_engine(runtime.url, poolclass=sa.NullPool)
    transfer = {"provider_category": Category.TRANSFER}
    with owner_transaction(engine, DEMO) as conn:
        add_accounts(conn, DEMO)
        out = record(conn, DEMO, "0", **transfer)
        back = record(conn, DEMO, "in", "75", account_id=CARD, **transfer)
        answer_transfer(conn, DEMO, TransferPair(out, back), False)
        accounts = accounts_on(conn, DEMO, DAY)
    reader = sa.create_engine(runtime.url, poolclass=sa.NullPool)
    replacements = iter(range(1, 100))

    def sync(*_: object) -> None:
        i = next(replacements)
        with owner_transaction(engine, DEMO) as conn:
            record(conn, DEMO, f"{i}", predecessor_source_id=f"{i - 1}", **transfer)

    with owner_transaction(reader, DEMO) as conn:
        sa.event.listen(reader, "after_cursor_execute", sync)
        rows, decisions = load_ledger(conn, DEMO)
    assert next(replacements) > 1
    matches = match_transfers(DEMO, accounts, rows, decisions)
    assert not matches.matched and not matches.unapplied


def test_answers_are_reversible_and_need_current_rows(
    runtime: Engine,  # noqa: F811
) -> None:
    pairs = {}
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            pair = TransferPair(
                record(conn, owner, "out"), record(conn, owner, "in", account_id=CARD)
            )
            pairs[owner] = pair
            for accepted in (True, False, None, True):
                assert answer_transfer(conn, owner, pair, accepted)
                expected = {} if accepted is None else {pair: accepted}
                assert answers(conn, owner)[1] == expected
            for category in (Category.HEALTH, Category.OTHER, None, Category.HEALTH):
                assert set_category(conn, owner, pair.outflow_id, category)
                assert answers(conn, owner)[0][pair.outflow_id] == category
    pair = pairs[DEMO]
    with owner_transaction(runtime, SECOND) as conn:
        for owner in (DEMO, SECOND):
            assert not set_category(conn, owner, pair.outflow_id, None)
            assert not answer_transfer(conn, owner, pair, False)
    with owner_transaction(runtime, DEMO) as conn:
        assert answers(conn, DEMO)[1] == {pair: True}
        new = record(conn, DEMO, "new", predecessor_source_id="out")
        # A screen that still shows the old row cannot save an unseen answer.
        assert not set_category(conn, DEMO, pair.outflow_id, Category.OTHER)
        assert not answer_transfer(conn, DEMO, pair, False)
        assert answers(conn, DEMO)[1] == {TransferPair(new, pair.inflow_id): True}


def test_concurrent_writes_keep_the_owners_answers(
    runtime: Engine,  # noqa: F811
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    engine = sa.create_engine(runtime.url, poolclass=sa.NullPool)
    with owner_transaction(engine, DEMO) as conn:
        add_accounts(conn, DEMO)
        out = record(conn, DEMO, "out", pending=True)
        back = record(conn, DEMO, "in", "75", account_id=CARD, pending=True)
        answer_transfer(conn, DEMO, TransferPair(out, back), False)

    def overlap(first: Callable[[Connection], Any], second: str) -> None:
        """Commit first only once the second sync has started waiting for it."""
        started = Event()

        def sync() -> None:
            with owner_transaction(engine, DEMO) as conn:
                started.set()
                account = CARD if second.endswith("in") else CHECKING
                record(
                    conn,
                    DEMO,
                    f"posted {second}",
                    "75" if second.endswith("in") else "-75",
                    account_id=account,
                    predecessor_source_id=second,
                )

        with ThreadPoolExecutor(1) as pool:
            with owner_transaction(engine, DEMO) as conn:
                first(conn)
                running = pool.submit(sync)
                assert started.wait(10)
                with pytest.raises(TimeoutError):
                    running.result(0.5)
            running.result(10)

    # Two institutions each replace one side of the same rejected pair.
    overlap(
        lambda conn: record(conn, DEMO, "posted out", predecessor_source_id="out"), "in"
    )
    with owner_transaction(engine, DEMO) as conn:
        rows, decisions = load_ledger(conn, DEMO)
        [new_out] = [r.id for r in rows if r.amount.amount < 0]
        [new_back] = [r.id for r in rows if r.amount.amount > 0]
        assert {new_out, new_back}.isdisjoint({out, back})
        assert decisions == [TransferDecision(TransferPair(new_out, new_back), False)]
    # The owner saves a category while a sync replaces that row.
    overlap(
        lambda conn: set_category(conn, DEMO, new_out, Category.HEALTH), "posted out"
    )
    with owner_transaction(engine, DEMO) as conn:
        [saved] = [r for r in load_ledger(conn, DEMO)[0] if r.amount.amount < 0]
        assert saved.id != new_out and saved.user_category == Category.HEALTH
        pair = TransferPair(saved.id, new_back)
        answer_transfer(conn, DEMO, pair, None)
    overlap(lambda conn: answer_transfer(conn, DEMO, pair, True), "posted in")
    with owner_transaction(engine, DEMO) as conn:
        assert [d.accepted for d in load_ledger(conn, DEMO)[1]] == [True]


def test_removed_rows_can_return(runtime: Engine) -> None:  # noqa: F811
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        conn.execute(
            sa.insert(CategoryOverride).values(
                owner_id=DEMO, transaction_id=row, category="health"
            )
        )
        remove_transaction(conn, DEMO, CHECKING, "a")
        assert load_ledger(conn, DEMO) == ([], [])
        assert record(conn, DEMO, "a", "-80") == row
        [returned], _ = load_ledger(conn, DEMO)
        assert returned.category == Category.HEALTH
        assert returned.amount.amount == Decimal(-80)
        # A removal delivered before the replacement loses nothing either.
        remove_transaction(conn, DEMO, CHECKING, "a")
        record(conn, DEMO, "b", predecessor_source_id="a")
        [replacement], _ = load_ledger(conn, DEMO)
        assert replacement.id != row
        assert replacement.category == Category.HEALTH


CHAIN = {"a": (None,), "b": (None, "a", "z"), "c": (None, "b"), "z": (None,)}


def random_changes(pick: Random, known: dict[str, set[UUID]]) -> list[Change]:
    """What a source can report: new, changed, replaced, moved and withdrawn rows."""
    changes: list[Change] = []
    for _ in range(pick.randint(1, 8)):
        name, group = pick.choice("abcz"), pick.randint(1, 6)
        source_id = f"{name}{group}"
        copies = known.setdefault(source_id, set())
        if pick.random() < 0.25:
            changes += [Remove(account, source_id) for account in sorted(copies)]
            continue
        older = pick.choice(CHAIN[name])
        account = CARD if pick.random() < 0.15 else CHECKING
        changes.append(
            Record(
                account_id=account,
                source_id=source_id,
                currency="USD",
                amount=Decimal(pick.randint(-9, 9)),
                posted_on=DAY,
                pending=pick.random() < 0.3,
                merchant=pick.choice([None, "Synthetic shop"]),
                provider_category=pick.choice([None, Category.DINING]),
                predecessor_source_id=older and f"{older}{group}",
                link_number=pick.randint(0, 2),
                authorized_on=pick.choice([None, DAY]),
                merchant_source_id=pick.choice([None, "synthetic-merchant"]),
                category_detail=pick.choice([None, "FOOD_AND_DRINK_COFFEE"]),
                category_confidence=pick.choice([None, "HIGH"]),
            )
        )
        if pick.random() < 0.9:
            # Without it, the answers wait on the old copy until a later move.
            others = sorted(copies - {account})
            changes += [Move(source_id, other, account) for other in others]
        copies.add(account)
    return changes


def shape(conn: Connection, owner: UUID, rounds: list[datetime]) -> list[object]:
    """Every row and answer of an owner, by the source's IDs and not by ours.

    Instead of the time since when a charge is known, it has the round.
    """
    rows = conn.execute(
        select(TransactionRow.__table__).where(TransactionRow.owner_id == owner)
    ).all()
    names = {row.id: (str(row.account_id), row.source_id) for row in rows}
    ours = {"owner_id", "id", "removed_at", "known_since"}
    found: list[object] = [
        sorted(
            (
                names[row.id],
                row.removed_at is None,
                bisect(rounds, row.known_since),
                repr({k: v for k, v in row._mapping.items() if k not in ours}),
            )
            for row in rows
        )
    ]
    for model in ANSWERS:
        table = model.__table__
        found.append(
            sorted(
                repr([names.get(v, v) for k, v in r._mapping.items() if k not in ours])
                for r in conn.execute(select(table).where(table.c.owner_id == owner))
            )
        )
    return found


def test_changes_in_one_batch_end_like_one_at_a_time(
    runtime: Engine,  # noqa: F811
) -> None:
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
    for seed_number in range(60):
        pick = Random(seed_number)
        known: dict[str, set[UUID]] = {}
        rounds = [random_changes(pick, known) for _ in range(6)]
        choices = [c for c in Category if c != Category.UNLINKED_CARDS]
        ends = []
        for owner in (DEMO, SECOND):
            chosen = Random(seed_number)
            seen = []
            began: list[datetime] = []
            with owner_transaction(runtime, owner) as conn:
                for changes in rounds:
                    began.append(conn.scalars(select(sa.func.clock_timestamp())).one())
                    if owner == DEMO:
                        for change in changes:
                            apply_one(conn, owner, change)
                    else:
                        apply_changes(conn, owner, changes)
                    seen.append(shape(conn, owner, began))
                    # The owner then answers for some of the rows that they see.
                    rows, _ = load_ledger(conn, owner)
                    ids = {
                        row.source_id: row.id
                        for row in conn.execute(
                            select(TransactionRow.id, TransactionRow.source_id)
                            .where(TransactionRow.current)
                            .order_by(TransactionRow.account_id)
                        )
                    }
                    names = sorted(ids)
                    assert len(rows) >= len(names)
                    for name in chosen.sample(names, min(3, len(names))):
                        category = chosen.choice(choices)
                        assert set_category(conn, owner, ids[name], category)
                        assert set_left_out(conn, owner, ids[name], True)
                    if len(names) > 1:
                        out, into = chosen.sample(names, 2)
                        pair = TransferPair(ids[out], ids[into])
                        assert answer_transfer(conn, owner, pair, True)
                for model in (*ANSWERS, TransactionRow):
                    conn.execute(sa.delete(model).where(model.owner_id == owner))
            ends.append(seen)
        assert ends[0] == ends[1], f"Random case {seed_number}"


def test_a_late_move_brings_the_waiting_answer(runtime: Engine) -> None:  # noqa: F811
    listed = Record(
        account_id=CARD,
        source_id="a",
        currency="USD",
        amount=Decimal(-5),
        posted_on=DAY,
        pending=False,
        merchant=None,
        provider_category=None,
    )
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        old = record(conn, DEMO, "a")
        assert set_category(conn, DEMO, old, Category.DINING)
        apply_changes(conn, DEMO, [Remove(CHECKING, "a")])
        apply_changes(conn, DEMO, [listed])
        assert load_ledger(conn, DEMO)[0][0].user_category is None
        apply_changes(conn, DEMO, [listed, Move("a", CHECKING, CARD)])
        (row,), _ = load_ledger(conn, DEMO)
        assert row.account_id == CARD and row.user_category == Category.DINING


def test_history_seeds_once(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    seed(admin)
    seed_history(admin)
    with admin.begin() as conn:
        rows, decisions = load_ledger(conn, DEMO)
        assert len(rows) > 200 and not decisions
        assert not conn.scalar(
            select(sa.func.count())
            .select_from(TransactionRow)
            .where(TransactionRow.owner_id != DEMO)
        )
        flow = cash_flow(DEMO, accounts_on(conn, DEMO, date(2026, 1, 1)), rows)
        assert len(flow.transfers.matched) == 51 and not flow.pending
        # Whatever someone changed while trying the demo survives another seed.
        pair = flow.transfers.matched[0]
        conn.execute(
            sa.insert(TransferLink).values(
                owner_id=DEMO,
                outflow_id=pair.outflow_id,
                inflow_id=pair.inflow_id,
                accepted=False,
            )
        )
        conn.execute(
            sa.insert(CategoryOverride).values(
                owner_id=DEMO, transaction_id=rows[0].id, category="other"
            )
        )
        removed = conn.scalars(
            select(TransactionRow.source_id).where(TransactionRow.id == rows[1].id)
        ).one()
        remove_transaction(conn, DEMO, rows[1].account_id, removed)
    before = everything(admin)
    for _ in range(2):
        seed(admin)
        seed_history(admin)
        assert everything(admin) == before


def test_runtime_logins(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from database.private import private_engine
    from database.provision_private import provision_private

    command.upgrade(CONFIG, "head")
    seed(admin)
    seed_history(admin)
    with admin.begin() as conn:
        for table in ("users", "sessions", "mfa_factors"):
            conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS auth")
            conn.exec_driver_sql(f"""CREATE TABLE auth.{table}(
                id uuid, user_id uuid, not_after timestamptz, deleted_at timestamptz,
                email_confirmed_at timestamptz, banned_until timestamptz,
                created_at timestamptz, factor_id uuid)""")
        conn.exec_driver_sql("""CREATE TABLE auth.webauthn_credentials(
            id uuid, user_id uuid, credential_id bytea, public_key bytea)""")
        rows = load_ledger(conn, DEMO)[0]
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    provision()
    provision_private()
    private_engine.cache_clear()
    private, reader = private_engine(), reader_engine()
    key = {"owner_id": DEMO, "transaction_id": rows[0].id}
    pair = {"owner_id": DEMO, "outflow_id": rows[0].id, "inflow_id": rows[1].id}
    changes = (
        sa.insert(CategoryOverride).values(**key, category="other"),
        sa.update(CategoryOverride).values(category="health"),
        sa.delete(CategoryOverride),
        sa.insert(TransferLink).values(**pair, accepted=True),
        sa.update(TransferLink).values(accepted=False),
        sa.delete(TransferLink),
        sa.insert(LeftOutTransaction).values(**key),
        sa.delete(LeftOutTransaction),
    )
    facts = (
        sa.update(TransactionRow).values(amount=0),
        sa.update(TransactionRow).values(provider_category="other"),
        sa.delete(TransactionRow),
        sa.insert(TransactionRow).values(
            owner_id=DEMO, id=uuid4(), provider_category="other"
        ),
    )
    moves = (
        sa.update(CategoryOverride).values(transaction_id=rows[1].id),
        sa.update(TransferLink).values(outflow_id=rows[2].id),
        sa.update(LeftOutTransaction).values(transaction_id=rows[1].id),
    )
    # The private login changes the owner's answers, never the original facts.
    with owner_transaction(private, DEMO) as conn:
        assert len(load_ledger(conn, DEMO)[0]) == len(rows)
        for statement in changes:
            assert conn.scalar(statement.returning(sa.literal(1))) == 1
    with owner_transaction(private, SECOND) as conn:
        assert not any(
            conn.execute(select(model)).all() for model in (*LEDGER, *ANSWERS)
        )
    with owner_transaction(private, DEMO) as conn:
        assert set_left_out(conn, DEMO, rows[0].id, True)
        assert set_category(conn, DEMO, rows[0].id, Category.OTHER)
        assert answer_transfer(conn, DEMO, TransferPair(rows[0].id, rows[1].id), True)
    with owner_transaction(reader, DEMO) as conn:
        assert len(load_ledger(conn, DEMO, demo=True)[0]) == len(rows)
    # The demo has no such choice, so its login cannot read one either.
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        owner_transaction(reader, DEMO) as conn,
    ):
        load_ledger(conn, DEMO)
    for engine, forbidden in ((private, facts + moves), (reader, facts + changes)):
        for statement in forbidden:
            with (
                pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
                owner_transaction(engine, DEMO) as conn,
            ):
                conn.execute(statement)
    private.dispose()
    private_engine.cache_clear()


def test_ledger_migration(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "0003")
    tables = set(sa.inspect(admin).get_table_names())
    seed(admin)
    # Today's models have newer columns, so they cannot read these.
    kept = [text(f"SELECT * FROM {t}") for t in ("accounts", "balance_observations")]
    with admin.connect() as conn:
        before = [conn.execute(query).all() for query in kept]
    # A migration login that owns the tables is still subject to forced RLS.
    with admin.begin() as conn:
        conn.exec_driver_sql("CREATE ROLE migrator NOSUPERUSER NOBYPASSRLS")
        conn.exec_driver_sql("GRANT ALL ON SCHEMA public TO migrator")
        conn.exec_driver_sql("GRANT CREATE ON DATABASE postgres TO migrator")
        for table in tables:
            conn.exec_driver_sql(f"ALTER TABLE {table} OWNER TO migrator")
        conn.exec_driver_sql("ALTER ROLE postgres SET role = migrator")
    fresh = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    with fresh.connect() as conn:
        assert conn.scalar(text("SELECT current_user")) == "migrator"
    command.upgrade(CONFIG, "0004")
    with admin.connect() as conn:
        # Forced, so that a login that owns the tables is restricted as well.
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        for model in LEDGER:
            assert conn.scalar(text(forced), {"t": model.__tablename__}) is True
    with admin.begin() as conn:
        add_accounts(conn, SECOND)
        # Today's code needs newer columns, so it cannot write these.
        out, back = UUID(int=901), UUID(int=902)
        for id, account, amount in ((out, CHECKING, -75), (back, CARD, 75)):
            conn.execute(
                sa.insert(TransactionRow).values(
                    owner_id=SECOND,
                    id=id,
                    account_id=account,
                    source_id=str(id),
                    currency="USD",
                    amount=amount,
                    posted_on=DAY,
                    pending=False,
                )
            )
    # The owner's own answers cannot be downloaded again, so keep them.
    for model, values in (
        (CategoryOverride, dict(transaction_id=out, category="other")),
        (TransferLink, dict(outflow_id=out, inflow_id=back, accepted=False)),
    ):
        with admin.begin() as conn:
            conn.execute(sa.insert(model).values(owner_id=SECOND, **values))
        with pytest.raises(sa.exc.IntegrityError):
            command.downgrade(CONFIG, "0003")
        with admin.begin() as conn:
            assert conn.scalar(select(sa.func.count()).select_from(model)) == 1
            conn.execute(sa.delete(model))
    with admin.begin() as conn:
        conn.execute(sa.delete(TransactionRow))
        for account in (CHECKING, CARD):
            conn.execute(sa.delete(AccountRow).where(AccountRow.id == account))
    command.downgrade(CONFIG, "0003")
    assert set(sa.inspect(admin).get_table_names()) == tables
    with admin.connect() as conn:
        assert before == [conn.execute(query).all() for query in kept]
    command.upgrade(CONFIG, "head")


def test_seeded_history_rolls_back(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    seed(admin)
    seed_history(admin)
    # The brokerage account uses a type added in 0003, which stops at 0003.
    with admin.begin() as conn:
        for table in ("transactions", "accounts"):
            column = "id" if table == "accounts" else "account_id"
            conn.execute(
                text(f"DELETE FROM {table} WHERE {column} = :id"), {"id": BROKERAGE}
            )
    command.downgrade(CONFIG, "base")
    assert sa.inspect(admin).get_table_names() == ["alembic_version"]


def left_out(conn: Connection, owner: UUID) -> set[UUID]:
    return {r.id for r in load_ledger(conn, owner)[0] if r.left_out}


def test_leaving_a_row_out_is_the_owners_answer(runtime: Engine) -> None:  # noqa: F811
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            row, spare = record(conn, owner, "a"), record(conn, owner, "b")
            assert left_out(conn, owner) == set()
            for _ in range(2):
                assert set_left_out(conn, owner, row, True)
                assert left_out(conn, owner) == {row}
            # The source changes the row, and the choice stays.
            assert record(conn, owner, "a", "-80", pending=False) == row
            assert left_out(conn, owner) == {row}
    with owner_transaction(runtime, DEMO) as conn:
        for _ in range(2):
            assert set_left_out(conn, DEMO, row, False)
            assert left_out(conn, DEMO) == set()
        assert not set_left_out(conn, DEMO, uuid4(), True)
        remove_transaction(conn, DEMO, CHECKING, "b")
        assert not set_left_out(conn, DEMO, spare, True)
    with owner_transaction(runtime, SECOND) as conn:
        assert len(left_out(conn, SECOND)) == 1


def test_a_replacement_stays_left_out(runtime: Engine) -> None:  # noqa: F811
    link = {"predecessor_source_id": "pending"}
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        pending = record(conn, DEMO, "pending", pending=True)
        assert set_left_out(conn, DEMO, pending, True)
        posted = record(conn, DEMO, "posted", **link)
        assert left_out(conn, DEMO) == {posted}
        # Deliveries repeat and arrive out of order.
        record(conn, DEMO, "pending", pending=True)
        record(conn, DEMO, "posted", **link)
        assert left_out(conn, DEMO) == {posted}
        # A withdrawn row that returns, or comes back under another ID.
        remove_transaction(conn, DEMO, CHECKING, "posted")
        assert left_out(conn, DEMO) == {pending}
        remove_transaction(conn, DEMO, CHECKING, "pending")
        assert left_out(conn, DEMO) == set()
        again = record(conn, DEMO, "again", **link)
        assert left_out(conn, DEMO) == {again}
        # Once brought back, replaying older versions does not leave it out again.
        assert set_left_out(conn, DEMO, again, False)
        record(conn, DEMO, "pending", pending=True)
        record(conn, DEMO, "again", **link)
        assert left_out(conn, DEMO) == set()


def test_left_out_migration(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    with admin.begin() as conn:
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        table = LeftOutTransaction.__tablename__
        assert conn.scalar(text(forced), {"t": table}) is True
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        assert set_left_out(conn, DEMO, row, True)
    # The choice exists nowhere else, so a rollback must not drop it.
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0009")
    assert everything(admin) == before
    with admin.begin() as conn:
        assert set_left_out(conn, DEMO, row, False)
    command.downgrade(CONFIG, "0009")
    with admin.connect() as conn:
        assert table not in sa.inspect(conn).get_table_names()
        assert conn.scalars(select(TransactionRow.id)).all() == [row]
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
