"""Give sample rows stored before RKI-59 their readable names.

It changes only names that the old seed wrote, in one transaction, so a repeated run
changes nothing and a name that someone edited stays.
"""

from uuid import UUID

from sqlalchemy import Engine, create_engine, text, update

from database.connection import maintenance_url
from database.demo import DEMO
from database.history import BROKERAGE, MERCHANTS, transactions
from database.models import AccountRow, SecurityRow, TransactionRow
from database.portfolio import snapshots
from database.seed import ACCOUNTS, NAMES


def rename_samples(engine: Engine) -> int:
    """Return how many rows changed."""
    accounts = {
        (a.owner_id, a.id): (f"Synthetic {a.kind.value} {a.id.int}", NAMES[a.id])
        for a in ACCOUNTS
    }
    accounts[DEMO, BROKERAGE] = (f"Synthetic brokerage {BROKERAGE.int}", "Brokerage")
    merchants: dict[str, list[UUID]] = {}
    for row in transactions():
        if row.merchant:
            merchants.setdefault(row.merchant, []).append(row.id)
    old_names = {name: old for old, name in MERCHANTS.items()}
    securities = {p.security for s in snapshots() for p in s.positions}

    changes = [
        update(AccountRow)
        .where(
            AccountRow.owner_id == owner_id,
            AccountRow.id == account_id,
            AccountRow.source == "synthetic",
            AccountRow.name == old,
        )
        .values(name=new)
        for (owner_id, account_id), (old, new) in accounts.items()
    ]
    changes += [
        update(TransactionRow)
        .where(
            TransactionRow.owner_id == DEMO,
            TransactionRow.id.in_(ids),
            TransactionRow.merchant == f"Synthetic {old_names.get(name, name.lower())}",
        )
        .values(merchant=name)
        for name, ids in merchants.items()
    ]
    changes += [
        update(SecurityRow)
        .where(
            SecurityRow.owner_id == DEMO,
            SecurityRow.id == security.id,
            SecurityRow.name == f"Synthetic {security.name.lower()}",
        )
        .values(name=security.name)
        for security in securities
    ]
    renamed = 0
    with engine.begin() as conn:
        for owner_id in {owner_id for owner_id, _ in accounts}:
            conn.execute(
                text("SELECT set_config('finance.owner_id', :owner, true)"),
                {"owner": str(owner_id)},
            )
            # Row security hides the other owner's rows, so each pass is partial.
            renamed += sum(conn.execute(change).rowcount for change in changes)
    return renamed


if __name__ == "__main__":
    count = rename_samples(create_engine(maintenance_url()))
    print(f"Renamed {count} sample rows.")
