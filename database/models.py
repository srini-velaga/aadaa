"""PostgreSQL mapping. Balance amounts use the account's native sign."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import CURRENCIES, AccountType
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Owner(Base):
    __tablename__ = "owners"
    id: Mapped[UUID] = mapped_column(primary_key=True)


class AccountRow(Base):
    __tablename__ = "accounts"
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str]
    kind: Mapped[str]
    currency: Mapped[str]
    source: Mapped[str]
    __table_args__ = (
        sa.UniqueConstraint("owner_id", "id", "currency"),
        sa.CheckConstraint(
            sa.column("kind").in_([k.value for k in AccountType]), name="account_kind"
        ),
        sa.CheckConstraint(
            sa.column("currency").in_(sorted(CURRENCIES)), name="account_currency"
        ),
    )


class Observation(Base):
    __tablename__ = "balance_observations"
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    account_id: Mapped[UUID] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), primary_key=True
    )
    currency: Mapped[str]
    amount: Mapped[Decimal | None] = mapped_column(sa.Numeric())
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.CheckConstraint(
            "amount > '-Infinity'::numeric AND amount < 'Infinity'::numeric",
            name="finite_amount",
        ),
    )


class Identity(Base):
    __tablename__ = "identities"
    issuer: Mapped[str] = mapped_column(primary_key=True)
    subject: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(sa.ForeignKey("owners.id"), unique=True)
    __table_args__ = (
        sa.CheckConstraint(
            "owner_id <> '00000000-0000-0000-0000-000000000001'",
            name="exclude_demo",
        ),
    )
