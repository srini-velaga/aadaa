"""Bring a database that has an older sample to the one of database.history.

It changes only the demo owner's sample transactions and their month-end balances, in
one transaction, so a repeated run changes nothing. It stops without changes when an
answer, such as another category, is stored for a transaction that has to go.
"""

from sqlalchemy import Engine, create_engine, delete, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert

from database.connection import maintenance_url
from database.demo import DEMO
from database.history import SOURCE, stored_balances, stored_transactions
from database.ledger import lock_ledger
from database.models import AccountRow, Observation, TransactionRow
from database.seed import ACCOUNTS


def update_samples(engine: Engine) -> tuple[int, int, int]:
    """Return how many transactions went, how many were written, and balances too."""
    rows, balances = stored_transactions(), stored_balances()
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
        samples = {account.id for account in ACCOUNTS if account.owner_id == DEMO}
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
        return gone, len(written), len(corrected)


if __name__ == "__main__":
    gone, written, corrected = update_samples(create_engine(maintenance_url()))
    print(
        f"Removed {gone} sample transactions, wrote {written} "
        f"and corrected {corrected} balances."
    )
