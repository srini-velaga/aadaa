"""Bring a database that has an older sample to the one of database.history.

It changes only the demo owner's sample transactions, balances and holdings, in one
transaction, so a repeated run changes nothing. It stops without changes when an answer,
such as another category, is stored for a transaction that has to go.
"""

from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import (
    Connection,
    Engine,
    create_engine,
    delete,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import insert

from database.connection import maintenance_url
from database.demo import DEMO
from database.history import (
    BROKERAGE,
    SOURCE,
    stored_balances,
    stored_transactions,
)
from database.holdings import load_holdings, record_holdings
from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    HoldingRow,
    HoldingSnapshotRow,
    Observation,
    SecurityRow,
    TransactionRow,
)
from database.portfolio import snapshots, stored_values
from database.seed import ACCOUNTS, stored_balance

# Only in samples from before RKI-259. The note had no price.
OLD_SECURITIES = [
    uuid5(NAMESPACE_URL, f"{BROKERAGE}/Synthetic {name}")
    for name in ("robotics company", "private note")
]


def _replace_holdings(conn: Connection) -> None:
    """A stored list of holdings never changes, so write all of them again."""
    new = snapshots()
    if all(load_holdings(conn, DEMO, BROKERAGE, s.as_of) == s for s in new):
        return
    for table in (HoldingRow, HoldingSnapshotRow):
        conn.execute(
            delete(table).where(table.owner_id == DEMO, table.account_id == BROKERAGE)
        )
    conn.execute(
        delete(SecurityRow).where(
            SecurityRow.owner_id == DEMO, SecurityRow.id.in_(OLD_SECURITIES)
        )
    )
    for snapshot in new:
        record_holdings(conn, snapshot)


def update_samples(engine: Engine) -> tuple[int, int, int]:
    """Return how many transactions went, how many were written, and balances too."""
    mine = [account for account in ACCOUNTS if account.owner_id == DEMO]
    rows = stored_transactions()
    balances = [
        *stored_balances(),
        *stored_values(),
        *(stored_balance(account) for account in mine),
    ]
    new = insert(TransactionRow).values(rows)
    facts = ("amount", "pending", "merchant", "provider_category")
    old_facts = tuple_(*(getattr(TransactionRow, name) for name in facts))
    new_facts = tuple_(*(new.excluded[name] for name in facts))
    write = new.on_conflict_do_update(
        index_elements=["owner_id", "id"],
        set_={name: new.excluded[name] for name in facts},
        where=old_facts.is_distinct_from(new_facts),
    )
    found = insert(Observation).values(balances)
    correct = found.on_conflict_do_update(
        index_elements=["owner_id", "account_id", "observed_at"],
        set_={"amount": found.excluded.amount},
        where=Observation.amount.is_distinct_from(found.excluded.amount),
    )
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(DEMO)},
        )
        samples = {BROKERAGE, *(account.id for account in mine)}
        stored = conn.scalars(
            select(AccountRow.id).where(
                AccountRow.owner_id == DEMO,
                AccountRow.id.in_(samples),
                AccountRow.source == "synthetic",
            )
        )
        if set(stored) != samples:
            raise SystemExit("This database has no sample accounts. Nothing changed.")
        lock_ledger(conn, DEMO)
        gone = conn.execute(
            delete(TransactionRow).where(
                TransactionRow.owner_id == DEMO,
                TransactionRow.source_id.startswith(SOURCE),
                TransactionRow.id.not_in([row["id"] for row in rows]),
            )
        ).rowcount
        written = conn.scalars(write.returning(TransactionRow.id)).all()
        corrected = conn.scalars(correct.returning(Observation.as_of)).all()
        _replace_holdings(conn)
        return gone, len(written), len(corrected)


if __name__ == "__main__":
    gone, written, corrected = update_samples(create_engine(maintenance_url()))
    print(
        f"Removed {gone} sample transactions, wrote {written} "
        f"and corrected {corrected} balances."
    )
