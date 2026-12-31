"""Insert fixed synthetic examples in a single local maintenance transaction."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from financial_core.accounts import Account, AccountType
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.dialects.postgresql import insert

from database.connection import maintenance_url
from database.demo import DEMO
from database.models import AccountRow, Observation, Owner

SECOND = UUID(int=2)
OBSERVED = datetime(2026, 1, 1, 12, tzinfo=UTC)
ACCOUNTS = (
    Account(DEMO, UUID(int=101), AccountType.CHECKING, "USD", Decimal("4285.50")),
    Account(DEMO, UUID(int=102), AccountType.SAVINGS, "USD", Decimal("3000.00")),
    Account(DEMO, UUID(int=103), AccountType.CREDIT_CARD, "USD", Decimal("642.18")),
    Account(DEMO, UUID(int=104), AccountType.SAVINGS, "USD", Decimal("2500.00")),
    Account(SECOND, UUID(int=201), AccountType.CHECKING, "EUR", Decimal("950.00")),
    Account(SECOND, UUID(int=202), AccountType.CREDIT_CARD, "USD", Decimal("-5.20")),
)
NAMES = {
    UUID(int=101): "Main checking",
    UUID(int=102): "Emergency savings",
    UUID(int=103): "Rewards card",
    UUID(int=104): "Vacation savings",
    UUID(int=201): "Euro checking",
    UUID(int=202): "Travel card",
}


def stored_balance(account: Account) -> dict[str, object]:
    return {
        "owner_id": account.owner_id,
        "account_id": account.id,
        "currency": account.currency,
        "observed_at": OBSERVED,
        "as_of": OBSERVED.date(),
        "amount": account.balance,
    }


def seed(engine: Engine) -> None:
    with engine.begin() as conn:
        for account in ACCOUNTS:
            conn.execute(
                text("SELECT set_config('finance.owner_id', :owner, true)"),
                {"owner": str(account.owner_id)},
            )
            conn.execute(
                insert(Owner).values(id=account.owner_id).on_conflict_do_nothing()
            )
            conn.execute(
                insert(AccountRow)
                .values(
                    owner_id=account.owner_id,
                    id=account.id,
                    name=NAMES[account.id],
                    currency=account.currency,
                    kind=account.kind.value,
                    source="synthetic",
                )
                .on_conflict_do_nothing(index_elements=["owner_id", "id"])
            )
            conn.execute(
                insert(Observation)
                .values(stored_balance(account))
                .on_conflict_do_nothing()
            )


if __name__ == "__main__":
    from database.history import seed_history
    from database.portfolio import seed_portfolio

    engine = create_engine(maintenance_url())
    seed(engine)
    seed_history(engine)
    seed_portfolio(engine)
